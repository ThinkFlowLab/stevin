"""A failure anywhere in a job's chain reaches the page.

A lasso answered "no claim written" within a second must say why. A Conjecturer's call can come back HTTP 400 — a model
that cannot turn its reasoning off, where the Conjecturer's turns ask for none — with the reason in the driver's log
only. So the catalogue's `reasoning.mandatory` is honoured (and a 400 that says so teaches it), every fault of a job is
collected and ends its lane on an `error` note, the fold shows the row's warning sign from it, and the central log
(logs/stevin.jsonl) has the line the sign opens at.
"""

import json
import os
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import TestServer

from agents import faults
from agents.ledger import Ledger
from server import stevinlog
from server.store import PageStore, validate

B = {"board": "t", "page": "1", "author": "a", "t0": 1}


# ---- the central log ----

def lines_of(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text().splitlines()]


def test_a_line_names_its_process_and_page_and_never_carries_a_token():
    stevinlog.setup("driver", board="t", page="1")
    try:
        stevinlog.write("proxy token app-GGRNxkPB9mVcK47AycWe3nUYxkAllQOZ, header Bearer sk-or-v1-abcdef0123456789", level="error")
    finally:
        stevinlog.setup("?")
    (line,) = lines_of(Path(os.environ["STEVIN_LOG"]))
    assert line["proc"] == "driver" and (line["board"], line["page"]) == ("t", "1") and line["level"] == "error"
    assert "GGRNx" not in line["msg"] and "abcdef0123" not in line["msg"] and "app-…" in line["msg"]
    assert line["at"].count("-") == 2 and isinstance(line["ts"], int)           # a date, not HH:MM:SS alone


def write_lines(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))


def test_the_view_opens_at_the_last_error_before_the_moment_and_leaves_other_pages_out(tmp_path):
    p = tmp_path / "stevin.jsonl"
    rows = []
    for i in range(300):
        row = {"ts": 1000 + i, "at": "2026-09-30T08:28:00", "proc": "driver", "level": "info", "msg": f"line {i}", "board": "t", "page": "1"}
        if i % 3 == 1:
            row["page"] = "2"                           # another page's driver: never shown here
        if i % 3 == 2:
            row.pop("board"); row.pop("page"); row["proc"] = "server"      # a service of every page: shown
        rows.append(row)
    rows[150]["level"] = "error"
    write_lines(p, rows)
    d = stevinlog.around("t", "1", at=1000 + 200, n=40, path=p)
    assert all(l.get("page") in (None, "1") for l in d["lines"])
    assert d["lines"][-1]["ts"] > 1200, "some lines after the moment too"
    assert max(l["ts"] for l in d["lines"] if l["ts"] <= 1200) == 1200
    # the focus: the last error line at or before the moment, if it is within the lines read
    d = stevinlog.around("t", "1", at=1000 + 160, n=40, path=p)
    focus = next(l for l in d["lines"] if l["o"] == d["focus"])
    assert focus["msg"] == "line 150" and focus["level"] == "error"
    # scrolling up and down, by offset
    up = stevinlog.around("t", "1", before=d["lines"][0]["o"], n=10, path=p)
    assert len(up["lines"]) == 10 and up["lines"][-1]["ts"] < d["lines"][0]["ts"] and up["more_up"]
    down = stevinlog.around("t", "1", after=d["lines"][-1]["o"], n=10, path=p)
    assert down["lines"][0]["ts"] > d["lines"][-1]["ts"]
    top = stevinlog.around("t", "1", before=up["lines"][0]["o"], n=1000, path=p)
    assert top["lines"][0]["msg"] == "line 0" and not top["more_up"]


def test_no_log_yet_is_an_empty_view(tmp_path):
    d = stevinlog.around("t", "1", at=5, path=tmp_path / "none.jsonl")
    assert d["lines"] == [] and d["focus"] is None


# ---- faults: collected per job, and the note that ends the lane ----

async def test_a_fault_goes_to_the_job_that_had_it_and_its_subtasks():
    import asyncio

    async def sub():
        faults.fault("kernel (http://k)", "/compile answered HTTP 502")

    async def job():
        mine = faults.collect()
        await asyncio.create_task(sub())
        return mine

    got = await asyncio.create_task(job())            # a job is a task of its own, as the driver starts it
    assert [f["where"] for f in got] == ["kernel (http://k)"]
    assert faults.summary(got + got) == "kernel (http://k): /compile answered HTTP 502 (and 1 more)"
    assert faults._FAULTS.get() is None, "outside a job nothing collects"


def test_a_failed_job_ends_its_lane_on_one_error_note_and_a_clean_one_closes_its_notes():
    from agents.driver import closing_notes
    cur = {"record": {"notes": [{"agent": "Genius", "lane": "genius"}, {"agent": "Formaliser", "lane": "formal"}]}}
    (bad,) = closing_notes("c-1", "genius", "failed: ClientError", "genius (m): HTTP 400", cur)
    assert bad["error"] == "genius (m): HTTP 400" and bad["done"] and bad["lane"] == "genius" and bad["agent"] == "Genius"
    assert validate({**bad, **B}) is None
    (ok,) = closing_notes("c-1", "genius", "answered", "", cur)
    assert "error" not in ok and ok["agent"] == "Genius"
    assert closing_notes("c-1", "librarian", "done", "", cur) == []


def test_an_error_is_a_string_on_a_note_that_ends_its_job():
    note = {"type": "progress", "id": "pg", **B, "claimId": "c-1", "agent": "Genius", "text": "x"}
    assert validate({**note, "done": True, "error": "HTTP 400"}) is None
    assert validate({**note, "error": "HTTP 400"}) is not None
    assert validate({**note, "done": True, "error": ""}) is not None
    assert validate({**note, "done": True, "error": {"x": 1}}) is not None


# ---- the fold: the row's warning sign, and the region's ----

def pen(sid, xs, y=20):
    return {"type": "stroke", "id": sid, **B, "pointerId": 1, "pointerType": "pen", "tool": "pen", "colour": "graphite",
            "points": [[x, y, 0.5, 0, 0, 16 * k] for k, x in enumerate(xs)]}


def test_the_sign_stands_until_a_tap_on_that_lane_and_leaves_the_marks_alone(tmp_path):
    st = PageStore(tmp_path, "t", "1")
    st.append(pen("s-1", [10, 20]))
    st.append({"type": "claim", "id": "c-1", **B, "strokeIds": ["s-1"], "recognitionId": "r-1", "prose": "p holds", "short": "p", "kind": "claim"})
    st.append({"type": "request", "id": "rq-1", **B, "claimId": "c-1", "verb": "ideas"})
    st.append({"type": "progress", "id": "pg-1", **B, "claimId": "c-1", "agent": "Genius", "lane": "genius", "text": "thinking"})
    st.append({"type": "progress", "id": "pg-2", **B, "claimId": "c-1", "agent": "Genius", "lane": "genius", "text": "failed",
               "done": True, "error": "genius (openai/gpt-6-astra): HTTP 400"})
    c = st.state()["claims"][0]
    assert c["record"]["fault"]["error"].endswith("HTTP 400") and c["record"]["fault"]["ts"]
    assert c["marks"] == ["open"] and c["record"]["notes"] == [], "not a mark, and the lane is not at work"
    # a tap on another lane leaves it; a tap on the same lane takes it away (the new job's note takes its place)
    st.append({"type": "request", "id": "rq-2", **B, "claimId": "c-1", "verb": "literature"})
    assert st.state()["claims"][0]["record"]["fault"]
    st.append({"type": "request", "id": "rq-3", **B, "claimId": "c-1", "verb": "try harder"})
    assert st.state()["claims"][0]["record"]["fault"] is None


def test_a_reading_whose_call_failed_is_a_region_with_the_sign_and_the_reason(tmp_path):
    st = PageStore(tmp_path, "t", "1")
    st.append(pen("s-1", [10, 20]))
    st.append({"type": "lasso", "id": "l-1", **B, "polygon": [[0, 0], [100, 0], [100, 100], [0, 100]], "strokeIds": ["s-1"], "region": True})
    st.append({"type": "recognition", "id": "r-1", **B, "strokeIds": ["s-1"], "kind": "expression", "text": "How do I repair c15?",
               "model": "m", "machine": "box", "seconds": 0.5, "lassoId": "l-1"})
    st.append({"type": "progress", "id": "pg-1", **B, "claimId": "", "recognitionId": "r-1", "agent": "Conjecturer",
               "text": "not read: the chain failed", "done": True, "error": "conjecturer (openai/gpt-6-astra): HTTP 400: Reasoning is mandatory"})
    (g,) = st.state()["regions"]
    assert g["placeholder"] and g["errorBy"] == "conjecturer" and "mandatory" in g["error"] and g["errorTs"]
    assert [r["id"] for r in st.state()["recognitions"]] == ["r-1"], "the reading itself stands, and is shown on the row"


# ---- the model that cannot turn its reasoning off ----

def _ok(content="{}"):
    return {"choices": [{"message": {"content": content}}], "usage": {"prompt_tokens": 5, "completion_tokens": 5}}


async def model_server(replies, catalogue=None):
    calls = []

    async def completions(req):
        body = await req.json()
        calls.append(body)
        status, reply = replies[min(len(calls) - 1, len(replies) - 1)]
        return web.json_response(reply, status=status)

    async def models(req):
        return web.json_response(catalogue) if catalogue is not None else web.Response(status=404)

    app = web.Application()
    app.router.add_post("/chat/completions", completions)
    app.router.add_get("/models", models)
    srv = TestServer(app)
    await srv.start_server()
    return srv, calls


def fresh_caps(monkeypatch):
    from agents import llm
    monkeypatch.setattr(llm, "_CAPS", {})
    monkeypatch.setattr(llm, "_CAPS_LOADED", set())


async def test_the_catalogue_s_mandatory_reasoning_is_asked_for_at_its_lowest_effort(monkeypatch):
    from agents.llm import LLM
    fresh_caps(monkeypatch)
    cat = {"data": [{"id": "openai/gpt-6-astra", "reasoning": {"mandatory": True, "supported_efforts": ["max", "high", "medium", "low"]}},
                    {"id": "deepseek/flash", "reasoning": {"mandatory": False, "supported_efforts": ["high", "low"]}}]}
    srv, calls = await model_server([(200, _ok())], cat)
    try:
        for model in ("openai/gpt-6-astra", "deepseek/flash"):
            llm = LLM({"url": f"http://127.0.0.1:{srv.port}", "model": model, "reasoning": {"enabled": False}}, {}, Ledger(), name="conjecturer")
            assert (await llm.chat([{"role": "user", "content": "x"}], tag="conjecturer"))["content"] == "{}"
        assert [c["reasoning"] for c in calls] == [{"effort": "low"}, {"enabled": False}]
    finally:
        await srv.close()


async def test_a_400_that_says_reasoning_is_mandatory_is_asked_once_more_and_remembered(monkeypatch):
    from agents.llm import LLM
    fresh_caps(monkeypatch)
    refusal = {"error": {"message": "Reasoning is mandatory for this endpoint and cannot be disabled.", "code": 400}}
    srv, calls = await model_server([(400, refusal), (200, _ok("[]")), (200, _ok("[]"))])        # no catalogue
    try:
        llm = LLM({"url": f"http://127.0.0.1:{srv.port}", "model": "x/new", "reasoning": {"enabled": False}}, {}, Ledger(), name="conjecturer")
        mine = faults.collect()
        assert (await llm.chat([{"role": "user", "content": "x"}], tag="c"))["content"] == "[]"
        assert (await llm.chat([{"role": "user", "content": "y"}], tag="c"))["content"] == "[]"
        assert [c["reasoning"] for c in calls] == [{"enabled": False}, {"effort": "low"}, {"effort": "low"}]
        assert mine == [], "answered in the end: not a fault"
    finally:
        await srv.close()


async def test_any_other_failed_call_is_a_fault_of_the_job_and_a_line_of_the_log(monkeypatch):
    from agents.llm import LLM
    fresh_caps(monkeypatch)
    srv, calls = await model_server([(502, {"error": {"message": "Provider returned error", "code": 502}, "user_id": "user_x"})])
    try:
        llm = LLM({"url": f"http://127.0.0.1:{srv.port}", "model": "m/x", "reasoning": {"enabled": False}}, {}, Ledger(), name="genius")
        mine = faults.collect()
        r = await llm.chat([{"role": "user", "content": "x"}], tag="g")
        assert r["content"] is None and len(calls) == 1
        assert mine[0]["where"] == "genius g (m/x)" and "HTTP 502" in mine[0]["text"]
        assert mine[0]["text"].endswith("s: Provider returned error") and "user_id" not in mine[0]["text"], "the upstream's message, not its JSON"
        assert any(l["level"] == "error" and "HTTP 502" in l["msg"] for l in lines_of(Path(os.environ["STEVIN_LOG"])))
    finally:
        await srv.close()


# ---- the reading and the server's side ----

class Bus:
    board, page = "t", "1"

    def __init__(self):
        self.events = []

    async def append(self, ev):
        self.events.append(ev)
        return ev

    async def state(self):
        return {"claims": [], "settings": {}}

    async def render(self, ids):
        return b"png"


async def test_a_reading_whose_call_failed_says_so_instead_of_no_claim_written():
    from agents.driver import read_lasso

    class Failing:
        async def chat(self, messages, **kw):
            faults.fault("conjecturer (openai/gpt-6-astra)", "HTTP 400: Reasoning is mandatory")
            return {"content": None, "error": "HTTP 400"}

    bus = Bus()
    mine = faults.collect()
    rec = {"id": "r-1", "strokeIds": ["s-1"], "kind": "expression", "text": "How do I repair c15?"}
    out = await read_lasso({"bus": bus, "llm_for": lambda role: Failing(), "log": lambda *a: None, "answers": None, "faults": mine}, rec, [])
    assert out == []
    last = bus.events[-1]
    assert last["done"] and last["text"] == "not read: the chain failed" and "Reasoning is mandatory" in last["error"]


def test_every_reading_the_driver_starts_collects_its_own_faults():
    """The driver reads a lasso in two places: on a tap while it runs, and for the lassos it was started for. The second
    passed no fault list, so a reading whose call failed (OpenAI refusing a temperature) said "no claim written" with
    no sign on its row."""
    import ast
    tree = ast.parse((Path(__file__).resolve().parent.parent / "agents" / "driver.py").read_text())
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "read_lasso"]
    assert len(calls) >= 2
    for c in calls:
        ctx = c.args[0]
        assert isinstance(ctx, ast.Dict) and any(isinstance(k, ast.Constant) and k.value == "faults" for k in ctx.keys), \
            f"read_lasso at line {c.lineno} gets no fault list of its own"


async def test_the_log_route_and_a_fallen_driver(aiohttp_client, tmp_path):
    from server.app import driver_fell, make_app
    app = make_app(pages_root=tmp_path / "pages")
    client = await aiohttp_client(app)
    st = app["pages"].store("t", "1")
    st.append(pen("s-1", [10, 20]))
    st.append({"type": "claim", "id": "c-1", **B, "strokeIds": ["s-1"], "recognitionId": "r-0", "prose": "p holds", "short": "p", "kind": "claim"})
    st.append({"type": "progress", "id": "pg-1", **B, "claimId": "c-1", "agent": "Formaliser", "lane": "formal", "text": "compiling"})
    st.append({"type": "lasso", "id": "l-1", **B, "polygon": [[0, 200], [100, 200], [100, 300], [0, 300]], "strokeIds": ["s-2"], "region": True})
    st.append(pen("s-2", [10, 20], y=250))
    st.append({"type": "recognition", "id": "r-1", **B, "strokeIds": ["s-2"], "kind": "group", "text": "x", "model": "m", "machine": "b",
               "seconds": 0.1, "lassoId": "l-1"})
    st.append({"type": "report", "id": "rp-1-ab", **B, "reportId": "rp-1-ab", "status": "requested"})
    st.append({"type": "report", "id": "rs-1", **B, "reportId": "rp-1-ab", "status": "running", "stage": "the outline", "author": "chair"})
    assert await driver_fell(app, "t", "1", "the page's driver stopped (exit 1)") == 3
    s = st.state()
    assert s["reports"][0]["status"] == "failed" and "driver stopped" in s["reports"][0]["error"]      # a report ends too
    assert s["claims"][0]["record"]["fault"]["error"] == "the page's driver stopped (exit 1)" and s["claims"][0]["record"]["notes"] == []
    assert next(g for g in s["regions"] if g["lassoId"] == "l-1")["errorBy"] == "conjecturer"
    d = await (await client.get("/api/log", params={"board": "t", "page": "1", "at": str(10 ** 13)})).json()
    assert any("driver stopped" in l["msg"] and l["level"] == "error" for l in d["lines"])
    assert (await client.get("/api/log", params={"board": "../x", "page": "1"})).status == 400


async def test_a_driver_that_ends_cleanly_with_work_open_closes_it_and_an_idle_one_writes_nothing(aiohttp_client, tmp_path):
    """When the server misses the socket's heartbeat the driver ends with exit 0, which is no idle stop: the searches
    and queued rows it left must not blink for good."""
    from server.app import make_app, watch_driver
    app = make_app(pages_root=tmp_path / "pages")
    await aiohttp_client(app)
    st = app["pages"].store("t", "1")
    st.append(pen("s-1", [10, 20]))
    st.append({"type": "claim", "id": "c-1", **B, "strokeIds": ["s-1"], "recognitionId": "r-0", "prose": "p holds", "short": "p", "kind": "claim"})

    class Ended:
        async def wait(self):
            return 0

    n = len(st.events)
    await watch_driver(app, "t", "1", Ended())
    assert len(st.events) == n, "an idle driver's clean end writes nothing"
    st.append({"type": "progress", "id": "pg-1", **B, "claimId": "c-1", "agent": "Formaliser", "lane": "formal", "text": "proof search · turn 5 of 40"})
    await watch_driver(app, "t", "1", Ended())
    rec = st.state()["claims"][0]["record"]
    assert rec["notes"] == [] and "with work still open" in rec["fault"]["error"]


async def test_what_a_driver_gone_with_the_last_server_left_open_ends_at_startup(aiohttp_client, tmp_path):
    # after a power cut, a row whose Formaliser was planning lemmas would count up for good
    import subprocess
    import sys

    from conftest import running
    from server.app import make_app
    run = tmp_path / ".run"
    run.mkdir()
    st = PageStore(tmp_path / "pages", "t", "1")
    st.append(pen("s-1", [10, 20]))
    st.append({"type": "claim", "id": "c-1", **B, "strokeIds": ["s-1"], "recognitionId": "r-0", "prose": "p holds", "short": "p", "kind": "claim"})
    st.append({"type": "progress", "id": "pg-1", **B, "claimId": "c-1", "agent": "Formaliser", "lane": "formal", "text": "planning lemmas"})
    PageStore(tmp_path / "pages", "my-board", "2").append({**pen("s-1", [10, 20]), "board": "my-board", "page": "2"})
    (run / "agents-t-1.pid").write_text(str(os.getpid()))          # after a boot the number is someone else's
    (run / "agents-my-board-2.pid").write_text("999999999")       # gone, and it left nothing open
    (run / "agents-gone-9.pid").write_text("999999999")           # no such page any more
    alive = running(subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", "agents.driver"]))
    (run / "agents-my-board-3.pid").write_text(str(alive.pid))   # a driver started by hand, still at work
    try:
        app = make_app(pages_root=tmp_path / "pages", orphans_in=run)
        await aiohttp_client(app)
        assert await app["orphan_sweep"] == 1
        c = app["pages"].store("t", "1").state()["claims"][0]["record"]
        assert c["notes"] == [] and "gone when the workspace server started" in c["fault"]["error"]
        assert c["fault"]["text"] == "stopped: the workspace restarted"
        assert sorted(p.name for p in run.glob("agents-*.pid")) == ["agents-my-board-3.pid"]
        assert len(app["pages"].store("my-board", "2").events) == 1
    finally:
        alive.kill()


def test_the_server_listens_on_an_address_that_is_not_up_yet():
    # a tunnel address may come after the server's bind; a documentation address stands in
    import socket
    from server.app import listening_sockets
    socks = listening_sockets(["127.0.0.1", "192.0.2.77"], 0)
    try:
        assert [s.getsockname()[0] for s in socks] == ["127.0.0.1", "192.0.2.77"]
        socket.create_connection(socks[0].getsockname(), timeout=2).close()
    finally:
        for s in socks:
            s.close()


def test_a_degraded_service_is_no_warning_sign_and_the_compile_error_is_the_rows_reason():
    """LeanSearch down, the retriever works from the local index: no ⚠ on every Formaliser job for that; the reason
    each ended, compile errors in all three attempts, reaches the row."""
    import asyncio

    from agents.driver import closing_notes
    from agents.formaliser import no_statement
    from server.store import fold

    class Bus:
        def __init__(self):
            self.events = []

        async def append(self, ev):
            self.events.append(ev)
            return ev

    got = faults.collect()
    faults.fault("Lemma retriever (search services)", "LeanSearch on the internet: Internal Server Error", kind="degraded")
    bus = Bus()
    tried = [{"attempt": n, "lean": "theorem claim_x : True := by\n  smul_right\n", "problem": "compiler errors:\n12:4 unknown identifier `smul_right`"}
             for n in (1, 2, 3)]
    asyncio.run(no_statement(bus, {"id": "c-1"}, tried))
    assert faults.summary(got) == "" and faults.degraded(got), "worked around: not the job's fault"
    ended = faults.ended()
    assert ended["reason"] == "no statement that compiles: attempt 3, line 12: unknown identifier `smul_right`"
    assert len(ended["outputs"]) == 3 and len(bus.events) == 3, "each attempt kept, to open from the row"
    (note,) = closing_notes("c-1", "formal", "no statement", faults.summary(got), None, ended)
    assert "error" not in note and note["reason"].startswith("no statement that compiles") and validate({**note, **B}) is None

    claim = {"type": "claim", "id": "c-1", **B, "t0": 1, "short": "x", "prose": "x", "kind": "claim", "symbols": {}, "dependsOn": [],
             "strokeIds": ["s-1"]}
    stroke = {"type": "stroke", "id": "s-1", **B, "t0": 0, "points": [[0, 0, 0.5, 0], [10, 10, 0.5, 1]], "tool": "pen"}
    tap = {"type": "request", "id": "rq-1", **B, "t0": 2, "claimId": "c-1", "verb": "formalise", "author": "W"}
    row = next(c for c in fold([stroke, claim, tap, {**note, **B, "t0": 3}])["claims"] if c["id"] == "c-1")
    assert row["smallPrint"].endswith("no statement that compiles: attempt 3, line 12: unknown identifier `smul_right`")
    assert row["record"].get("fault") is None and row["evidence"]["outputs"] == ended["outputs"]
    real = closing_notes("c-1", "formal", "failed", "kernel (http://k): /compile answered HTTP 502", None, ended)[0]
    row = next(c for c in fold([stroke, claim, tap, {**real, **B, "t0": 3}])["claims"] if c["id"] == "c-1")
    assert row["record"]["fault"]["error"].startswith("kernel"), "a failure the job could not work around keeps the sign"


def test_a_runaway_note_reaches_the_agents_later_calls_in_the_job_and_the_told_record():
    """A job's later turns may run away after an earlier retry has recovered: the note reaches them."""
    import asyncio

    from agents.told import Counting, Told

    seen = []

    class Inner:
        async def chat(self, messages, **kw):
            seen.append(messages[0]["content"])
            return {"content": "x", "cost": 0.0, **({"runaway_note": "Avoid guessing.", "reasoning_files": ["logs/reasoning/a.txt"]}
                                                     if len(seen) == 1 else {})}
    told = Told()
    planner, genius = Counting(Inner(), told, "planner"), Counting(Inner(), told, "genius")
    asyncio.run(planner.chat([{"role": "system", "content": "You plan."}, {"role": "user", "content": "1"}], tag="planner"))
    asyncio.run(planner.chat([{"role": "system", "content": "You plan."}, {"role": "user", "content": "2"}], tag="planner"))
    asyncio.run(genius.chat([{"role": "system", "content": "You answer."}, {"role": "user", "content": "3"}], tag="genius"))
    assert seen == ["You plan.", "You plan.\n\nAvoid guessing.", "You answer."], "the planner's later call only"
    ev = told.event()
    assert ev["reasoning"] == ["logs/reasoning/a.txt"] and ev["runaway"] == [{"role": "planner", "note": "Avoid guessing."}]


def test_a_jobs_calls_tick_on_its_row_with_the_rate_and_the_lane():
    import asyncio
    import time

    from agents.driver import JobTicker

    sent = []

    class Bus:
        async def notify(self, ev):
            sent.append(ev)
    t = JobTicker(Bus(), "c-1", "formal", "prove")
    asyncio.run(t.tick("planner", "planner", {"in": 40000, "thinking": 330000, "answer": 0, "usd": 0.4}, time.monotonic() - 1000))
    (ev,) = sent
    assert ev["type"] == "ticker" and ev["claimId"] == "c-1" and ev["lane"] == "formal" and ev["verb"] == "prove"
    assert ev["agent"] == "Formaliser (planning)" and 320 <= ev["rate"] <= 330 and ev["seconds"] >= 1000 and "final" not in ev
    # each call names itself, so that a row with a tree at work adds its calls up
    start = time.monotonic()
    asyncio.run(t.tick("critic", "attack", {"in": 1}, start))
    asyncio.run(t.tick("critic", "attack", {"in": 2}, start))
    asyncio.run(t.tick("critic", "attack", {"in": 1}, start + 0.5))
    assert sent[1]["call"] == sent[2]["call"] != sent[3]["call"] and sent[1]["call"].startswith("attack@")
    from server.app import TICKER_KEYS
    assert "call" in TICKER_KEYS, "the server passes it on"


def test_what_counts_as_a_job_that_did_what_it_was_asked():
    """The `told` statuses recorded on the pages this was written from, sorted: a fault behind the first group was worked around."""
    done = ["agrees", "answered", "answered, 2 rounds", "answered, quick", "stands", "hole", "counterexample", "cancelled",
            "already", "awaiting signature", "conditional", "planned", "proved", "refuted", "signed", "hint written",
            "ill-posed, 1 rounds", "redrawn as f1", "3 found", "2 pages read · unidentified", "read from its source · preprint",
            "done: 12 pages, 0 open objections", "reviewed", "3 of 4 statements · sign the plan"]
    undone = ["failed: RuntimeError", "failed: the model did not answer: HTTP 402", "unanswered, 2 rounds", "no statement",
              "no plan", "search stopped", "search stopped · the tree ended open", "nothing found", "no answer", "not proved",
              "a gap in the answer (2)", "gap", "statement refused"]
    assert [s for s in done if not faults.delivered(s)] == []
    assert [s for s in undone if faults.delivered(s)] == []
