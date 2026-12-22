"""The Chair works a task through: its actions are tools inside the turn, each
answering at once; a refusal says what would do instead; it waits for the jobs it started and reads what came of them;
a formalisation ends at the statement with a button to it; an offer is a button; a message during a task goes in at its
next step; Stop ends the task and the jobs it started."""

import asyncio
import json
import time

from agents import chair
from agents.ledger import Ledger
from agents.llm import FakeLLM
from server import typed
from server.app import asked_row, asked_tap
from server.store import fold, validate
from conftest import as_driver


def stroke(i, y):
    return {"type": "stroke", "id": f"s-{i}", "author": "author1", "t0": 1, "tool": "pen", "colour": "graphite",
            "points": [[10, y, 0.5, 0, 0, 0], [80, y + 10, 0.5, 0, 0, 16]]}


PAGE = [stroke(1, 10), stroke(2, 60),
        {"type": "claim", "id": "c-d", "author": "conjecturer", "strokeIds": ["s-1"], "short": "d", "kind": "definition",
         "prose": "Let $G$ be a finite group."},
        {"type": "claim", "id": "c-q", "author": "conjecturer", "strokeIds": ["s-2"], "short": "q", "kind": "question",
         "prose": "Is the identity of $G$ unique?"}]


class Bus:
    """The page as the server keeps it, enough for a task: the Chair's typed rows written as the server writes them, and a
    Formaliser that answers each formalise tap with the read-backs it is given, in order."""
    page = "1"

    def __init__(self, readbacks=(), formalise_after=0.05):
        self.log = [dict(e, seq=i + 1, ts=1000 + i, board="t", page="1") for i, e in enumerate(PAGE)]
        self.readbacks = list(readbacks)
        self.after = formalise_after
        self.tickers: list[dict] = []
        self.jobs: list = []

    async def events(self): return list(self.log)
    async def state(self): return fold(self.log)
    async def state_of(self, p): return fold(self.log)
    async def pages(self): return ["1"]

    async def notify(self, ev):
        self.tickers.append(ev)

    def _put(self, ev):
        ev = dict(ev, seq=len(self.log) + 1, ts=int(time.time() * 1000), board="t", page="1")
        assert validate(ev) is None, (validate(ev), ev)
        self.log.append(ev)
        return ev

    async def append(self, ev):
        if ev["type"] == "text" and ev.get("via") == "chair-ask":
            ev = typed.materialise({**ev, "board": "t", "page": "1", "x": 10, "y": 300 + 60 * len(self.log), "size": 22, "colour": "graphite"})
            out = self._put(ev)
            row = self._put(asked_row(out, fold(self.log)))
            for tap in asked_tap(out, row):
                self._put(tap)
            return out
        out = self._put(ev)
        if ev["type"] == "request" and ev["verb"] in ("formalise", "reformalise"):
            self.jobs.append(asyncio.create_task(self.formaliser(ev)))
        return out

    async def formaliser(self, req):
        t0 = int(time.time() * 1000)
        await asyncio.sleep(self.after)
        rb = self.readbacks.pop(0)
        if rb is None:                            # no statement compiled: only the job's record
            self._put({"type": "told", "id": f"td-{len(self.log)}", "claimId": req["claimId"], "author": "driver", "lane": "formal",
                       "agent": "Formaliser", "verb": req["verb"], "status": "no statement", "requestId": req["id"], "t0": t0,
                       "told": {"index": [], "definitions": [], "notes": [], "chars": 10}, "pulled": [], "calls": 3, "cost": 0.01,
                       "seconds": 0.1, "prompt": "x"})
            return
        self._put({"type": "statement", "id": f"st-{len(self.log)}", "claimId": req["claimId"], "author": "formaliser", "name": "U",
                   "theorem": "u", "lean": "theorem u : True := by sorry", "readback": rb, "preambleDecls": 0})
        self._put({"type": "told", "id": f"td-{len(self.log)}", "claimId": req["claimId"], "author": "driver", "lane": "formal",
                   "agent": "Formaliser", "verb": req["verb"], "status": "statement", "requestId": req["id"], "t0": t0,
                   "told": {"index": [], "definitions": ["d1"], "notes": [], "chars": 10}, "pulled": [], "calls": 1, "cost": 0.02,
                   "seconds": 0.1, "prompt": "x"})


def call(tool, **args):
    return {"tag": "chair", "match": "", "once": True, "reply": json.dumps({"tool": tool, "args": args})}


def say(text="Formalise the whole result as one statement"):
    return {"type": "say", "id": "sy-1", "author": "author1", "text": text, "source": "keyboard"}


def test_a_formalisation_is_worked_through_to_a_statement_to_sign(monkeypatch):
    """Asked to formalise a question, the Chair sees the refusal in its terms, writes a claim, hints and formalises; the
    turn replies once the work is handed over, and the follow-up reads the read-back and tries again."""
    script = [call("page.do", verb="formalise", row="q1"),
              call("page.write", kind="claim", text="The identity of a finite group $G$ is unique."),
              call("page.hint", rows=["c1"], text="Uniqueness: any $e'$ with $e' g = g$ for all $g$ equals $1$."),
              call("page.do", verb="formalise", row="c1"),
              {"tag": "chair", "match": "", "reply": "c1 is written with your hint as n1, and is being formalised; I will read it back.", "once": True},
              call("page.do", verb="reformalise", row="c1", why="the read-back drops the uniqueness"),
              {"tag": "chair", "match": "", "reply": "The read-back dropped uniqueness; c1 is being formalised again.", "once": True},
              {"tag": "chair", "match": "", "reply": "c1 now says what you asked: the identity is unique. Sign it if that is what you mean."}]
    llm = FakeLLM(script, Ledger())

    async def go():
        bus = Bus(readbacks=["$G$ has an identity.", "Every $e'$ with $e' g = g$ for all $g$ is $1$."])
        bus.log.append(dict(say(), seq=len(bus.log) + 1, ts=5000, board="t", page="1"))
        out = await chair.turn(bus, llm, [bus.log[-1]], log=lambda *a: None)
        await asyncio.gather(*bus.jobs)
        again = await chair.follow_up(bus, llm, out, log=lambda *a: None)
        await asyncio.gather(*bus.jobs)
        last = await chair.follow_up(bus, llm, again, log=lambda *a: None)
        return bus, out, again, last
    bus, out, again, last = asyncio.run(go())
    results = [c["last"] for c in llm.calls[1:5]]
    assert "refused: q1 is a question; only a claim or an example can be formalised. Write it as a claim first" in results[0]
    assert "c1 written" in results[1] and "n1 on c1" in results[2] and "started: formalise on c1; you follow up when it has ended" in results[3]
    assert out["steps"] == ["wrote c1", "note n1 on c1", "formalising c1"] and out["text"].startswith("c1 is written")
    first = llm.calls[5]["last"]                                                                  # the follow-up's prompt
    assert "formalise on c1: formalise ended: statement" in first and "$G$ has an identity." in first
    assert again["steps"] == ["formalising again c1: the read-back drops the uniqueness"] and again["followUp"] == out["id"]
    assert "Every $e'$" in llm.calls[-1]["last"] and last["text"].startswith("c1 now says")
    reqs = [e for e in bus.log if e["type"] == "request"]
    assert [(r["verb"], r["claimId"], r["by"]) for r in reqs] == [("formalise", reqs[0]["claimId"], "chair"), ("reformalise", reqs[0]["claimId"], "chair")]
    note = next(c for c in fold(bus.log)["claims"] if c["ref"] == "n1")
    assert note["kind"] == "note" and note["appliesTo"] == ["c1"]                               # the hint is on the page
    assert "proposals" not in out and last["proposals"] == [{"kind": "show", "row": "c1", "id": "p1"}]   # the signature is his
    assert any(t.get("steps") == out["steps"][:1] for t in bus.tickers)                          # each step went to the page live


def test_a_job_that_wrote_no_statement_is_said(monkeypatch):
    """A re-formalization that ends with no statement must not be taken for one still running, as the earlier statement
    suggests. The follow-up says the job wrote nothing new."""
    script = [call("page.write", kind="claim", text="The identity is unique."), call("page.do", verb="formalise", row="c1"),
              {"tag": "chair", "match": "", "reply": "Formalising c1.", "once": True},
              call("page.do", verb="reformalise", row="c1"), {"tag": "chair", "match": "", "reply": "Formalising c1 again.", "once": True},
              {"tag": "chair", "match": "", "reply": "No new statement compiled; c1 still says less."}]
    llm = FakeLLM(script, Ledger())

    async def go():
        bus = Bus(readbacks=["$G$ has an identity.", None])
        bus.log.append(dict(say(), seq=len(bus.log) + 1, ts=5000, board="t", page="1"))
        out = await chair.turn(bus, llm, [bus.log[-1]], log=lambda *a: None)
        await asyncio.gather(*bus.jobs)
        again = await chair.follow_up(bus, llm, out, log=lambda *a: None)
        await asyncio.gather(*bus.jobs)
        return await chair.follow_up(bus, llm, again, log=lambda *a: None)
    last = asyncio.run(go())
    assert "reformalise ended: no statement (no new statement was written: the one below, if any, is the earlier one)" in llm.calls[-1]["last"]
    assert last["text"].startswith("No new statement")


def test_every_refusal_is_said_in_the_models_terms(monkeypatch):
    asks = [("page.do", {"verb": "prove", "row": "e1"}, "e1's current statement is not signed; a proof search follows the mathematician's signature"),
            ("page.do", {"verb": "sing", "row": "q1"}, "verb must be one of"),
            ("page.do", {"verb": "ideas", "row": "z9"}, "no row z9 on this page"),
            ("page.do", {"verb": "attack", "row": "d1"}, "d1 is a definition; only a claim or an example can be attacked"),
            ("page.do", {"verb": "reformalise", "row": "e1"}, "e1 has no statement yet"),
            ("page.do", {"verb": "research", "row": "q1"}, 'a research task starts only on the mathematician\'s tap. Propose it in your reply\'s actions: {"propose": "research"'),
            ("page.write", {"kind": "lemma", "text": "x"}, "kind must be one of"),
            ("page.write", {"kind": "note", "text": "x", "about": ["c9"]}, "c9 not on this page"),
            ("page.write", {"kind": "claim", "text": "y", "about": ["c9"]}, "written"),       # about matters to a note only
            ("page.hint", {"rows": [], "text": "x"}, "needs rows"),
            ("page.wait", {"rows": ["c9"]}, "tool must be one of")]   # no such tool: the Chair never waits
    script = [call("page.write", kind="example", text="The trivial group.")] + [call(t, **a) for t, a, _ in asks] + \
             [{"tag": "chair", "match": "", "reply": "Done."}]
    llm = FakeLLM(script, Ledger())
    bus = Bus()
    bus.log.append(dict(say("Write an example"), seq=len(bus.log) + 1, ts=5000, board="t", page="1"))
    asyncio.run(chair.turn(bus, llm, [bus.log[-1]], log=lambda *a: None))
    results = [c["last"] for c in llm.calls[2:]]
    for (tool, _, want), got in zip(asks, results):
        assert "refused: " + want in got or want in got, (tool, want, got[:300])
    assert not [e for e in bus.log if e["type"] == "request"]


def test_a_formalise_on_a_row_at_work_or_with_a_statement_is_refused():
    st = {"claims": [{"id": "c-c", "ref": "c1", "kind": "claim", "record": {"notes": [{"lane": "formal", "agent": "Formaliser"}]}},
                     {"id": "c-e", "ref": "c2", "kind": "claim", "record": {"statement": {"id": "st-1", "readback": "x"}}},
                     {"id": "c-s", "ref": "c3", "kind": "claim", "record": {"statement": {"id": "st-2"}, "signature": {"statementId": "st-2"}}}]}

    class B:
        async def state(self): return st
    task = chair.Task()
    tools = {t.name: t for t in chair.task_tools(B(), task, "ch-1", chair.Ticker(B(), []))}
    run = lambda **a: asyncio.run(tools["page.do"].handler(a))
    assert "already being worked on there; say so, and that you will follow up" in run(verb="formalise", row="c1")
    assert "already has a statement; read it (page.get) and reformalise" in run(verb="formalise", row="c2")
    assert "signed; only the mathematician changes a signed statement" in run(verb="reformalise", row="c3")
    assert task.started == [] and not task.acting


def test_a_message_during_a_task_goes_in_at_its_next_step(monkeypatch):
    task = chair.Task()
    late = {"type": "say", "id": "sy-2", "author": "author1", "text": "Use $G$ abelian.", "source": "keyboard"}
    script = [call("page.write", kind="claim", text="The identity is unique."), call("page.do", verb="formalise", row="c1"),
              {"tag": "chair", "match": "", "reply": "Formalising c1, with $G$ abelian as you said."}]
    llm = FakeLLM(script, Ledger())

    class Late(Bus):
        async def append(self, ev):
            out = await super().append(ev)
            if ev["type"] == "text" and not task.inbox:     # the message comes in while the task writes its row
                self.log.append(dict(late, seq=len(self.log) + 1, ts=6000, board="t", page="1"))
                task.inbox.append(self.log[-1])             # as the driver's scan does while a task acts
            return out

    async def go():
        bus = Late(readbacks=["unique"])
        bus.log.append(dict(say(), seq=len(bus.log) + 1, ts=5000, board="t", page="1"))
        return await chair.turn(bus, llm, [bus.log[-1]], log=lambda *a: None, task=task)
    out = asyncio.run(go())
    after = next(c["last"] for c in llm.calls[1:] if "wrote meanwhile" in c["last"])        # in the next tool's result
    assert "The mathematician wrote meanwhile" in after and "Use $G$ abelian." in after
    assert out["sayIds"] == ["sy-1", "sy-2"] and task.inbox == []                               # answered by the task's reply


def test_an_offer_is_a_task_button():
    text, jobs, props, dropped = chair.actions('I can do that.\n```actions\n[{"propose": "task", "text": "Formalise the whole result as one claim"}]\n```', [])
    assert jobs == [] and dropped == [] and props == [{"kind": "task", "text": "Formalise the whole result as one claim", "id": "p1"}]
    ev = {"type": "chair", "id": "ch-1", "author": "chair", "role": "reply", "sayIds": [], "text": "x", "proposals": props,
          "steps": ["wrote c1"], "board": "t", "page": "1"}
    assert validate(ev) is None
    assert validate({**ev, "steps": ["x" * 2000] * 60}) is None, "every step, whole (R-111)"
    assert "steps" in validate({**ev, "steps": [{"x": 1}]})


# ---- in the driver's loop: Stop ends the task and the jobs it started; a message joins a running task ----

class LoopBus(Bus):
    """The bus as the driver's loop uses it: every event it has seen is in its inbox, as PageBus keeps them."""
    closed = None

    async def wait_for(self, pred, timeout):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            for m in list(self.log):
                if pred(m):
                    return m
            await asyncio.sleep(0.01)
        return None


async def until(cond, what, s=5.0):
    for _ in range(int(s / 0.01)):
        if cond():
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"timed out: {what}")


async def in_the_loop(monkeypatch, script, then):
    """The driver's loop on a LoopBus with the Chair's model scripted and every Genius job running until it is stopped;
    `then(bus)` acts as the mathematician, after which the page closes."""
    from agents import driver

    async def forever(*a, **kw):
        await asyncio.sleep(100)
        return "answered"
    monkeypatch.setattr(driver, "work_genius", forever)
    llm = FakeLLM(script, Ledger())
    bus = LoopBus()
    bus.log.append(dict(say("Give me ideas on this"), seq=len(bus.log) + 1, ts=int(time.time() * 1000), board="t", page="1"))
    ctx = {"bus": bus, "log": lambda *a: None, "budgets": {"chair": {}, "genius": {}}, "llm_for": lambda role: llm}
    loop = asyncio.create_task(driver.interactive_loop(ctx, [], idle=60, report={"claims": []}))
    try:
        await then(bus, llm)
    finally:
        bus.log.append({"type": "closed", "reason": "test"})
        await asyncio.wait_for(loop, 5)
    return bus, llm


async def test_stop_ends_the_task_and_the_jobs_it_started(monkeypatch):
    script = [call("page.write", kind="claim", text="The identity is unique."), call("page.do", verb="ideas", row="c1"),
              {"tag": "chair", "match": "", "reply": "never reached", "delay": 30}]      # the reply is still being written

    async def then(bus, llm):
        await until(lambda: len(llm.calls) >= 3, "the task's last call")
        bus._put({"type": "stop", "id": "stop-1", "author": "author1", "sayIds": ["sy-1"]})
        await until(lambda: any(e["type"] == "cancel" for e in bus.log), "the task's job undone")
    bus, llm = await in_the_loop(monkeypatch, script, then)
    req = next(e for e in bus.log if e["type"] == "request")
    cancel = next(e for e in bus.log if e["type"] == "cancel")
    assert req["by"] == "chair" and cancel["requestIds"] == [req["id"]] and cancel["lane"] == "genius"
    assert not any(e["type"] == "chair" for e in bus.log)                 # stopped: no reply, the panel asks why
    assert len(llm.calls) == 3


async def test_a_message_during_a_task_does_not_stop_it(monkeypatch):
    script = [call("page.write", kind="claim", text="The identity is unique."), call("page.do", verb="ideas", row="c1"),
              {"tag": "chair", "match": "", "reply": "Started ideas on c1.", "delay": 0.5, "once": True},
              {"tag": "chair", "match": "", "reply": "Noted: $G$ abelian."}]

    async def then(bus, llm):
        await until(lambda: len(llm.calls) >= 3, "the task's last call")
        bus._put({"type": "say", "id": "sy-2", "author": "author1", "text": "Take $G$ abelian.", "source": "keyboard"})
        await until(lambda: sum(1 for e in bus.log if e["type"] == "chair") == 2, "the task's reply and the message's own")
    bus, llm = await in_the_loop(monkeypatch, script, then)
    first, second = [e for e in bus.log if e["type"] == "chair"]
    assert first["sayIds"] == ["sy-1"] and second["sayIds"] == ["sy-2"] and "Take $G$ abelian." in llm.calls[-1]["last"]
    assert not any(e["type"] == "cancel" for e in bus.log)                # its job goes on


async def test_cancel_all_at_a_hold_ends_a_task_and_its_jobs_and_says_so(monkeypatch):
    script = [call("page.write", kind="claim", text="The identity is unique."), call("page.do", verb="ideas", row="c1"),
              {"tag": "chair", "match": "", "reply": "never reached", "delay": 30}]

    async def then(bus, llm):
        await until(lambda: len(llm.calls) >= 3, "the task's last call")
        bus._put({"type": "halt", "id": "ha-1", "author": "server", "reason": "cancelled at a hold"})
        await until(lambda: any(e["type"] == "chair" for e in bus.log) and any(e["type"] == "cancel" and e["lane"] == "genius"
                                                                               and e["claimId"] != "c-q" for e in bus.log), "all cancelled")
    bus, _ = await in_the_loop(monkeypatch, script, then)
    reply = next(e for e in bus.log if e["type"] == "chair")
    assert reply["cancelled"] and reply["sayIds"] == ["sy-1"]
    req = next(e for e in bus.log if e["type"] == "request")
    assert any(e["type"] == "cancel" and req["id"] in e["requestIds"] for e in bus.log)


# ---- two writes with LaTeX are read, and a reply never says rows are up that were not written ----

TWO_WRITES = ('{"tool": "page.write", "args": {"kind": "definition", "text": "A move replaces $m,n$ by $\\gcd(m,n)$ and '
              '$\\operatorname{lcm}(m,n)/\\gcd(m,n)$, $\\frac{1}{2}$ aside."}}\n'
              '{"tool": "page.write", "args": {"kind": "claim", "text": "Exactly one entry $> 1$ remains."}}')


def test_tool_calls_with_single_backslashes_are_read():
    from agents.tools import parse_call, parse_calls
    calls = parse_calls(TWO_WRITES, ("page.write",))
    assert [c["args"]["kind"] for c in calls] == ["definition", "claim"]
    assert "$\\gcd(m,n)$" in calls[0]["args"]["text"] and "\\frac{1}{2}" in calls[0]["args"]["text"]      # not a form feed
    one = parse_call(TWO_WRITES.split("\n")[0], ("page.write",))
    assert "\\operatorname{lcm}" in one["args"]["text"]


def test_the_rows_asked_for_are_written_from_calls_with_latex():
    llm = FakeLLM([{"tag": "chair", "match": "", "once": True, "reply": TWO_WRITES},
                   {"tag": "chair", "match": "", "reply": "d1 and c1 are on the page."}], Ledger())
    bus = Bus()
    bus.log = bus.log[:2]                                                    # an empty page but for the ink
    bus.log.append(dict(say("Write it as a definition and a claim"), seq=3, ts=5000, board="t", page="1"))
    out = asyncio.run(chair.turn(bus, llm, [bus.log[-1]], log=lambda *a: None))
    kinds = [c["kind"] for c in fold(bus.log)["claims"]]
    assert kinds == ["definition", "claim"] and out["steps"] == ["wrote d1", "wrote c1"] and out["text"] == "d1 and c1 are on the page."


def test_a_reply_that_names_rows_nobody_wrote_is_sent_back_then_said():
    llm = FakeLLM([{"tag": "chair", "match": "", "reply": "Both rows are up: d1 sets up the game and c1 states the result. $c_1$ aside."}], Ledger())
    bus = Bus()
    bus.log = bus.log[:2]
    bus.log.append(dict(say("Write it as a definition and a claim; not like q9"), seq=3, ts=5000, board="t", page="1"))
    out = asyncio.run(chair.turn(bus, llm, [bus.log[-1]], log=lambda *a: None))
    assert "Your reply names d1, c1, which are not on the page: nothing wrote them" in llm.calls[1]["last"]   # q9 is his own word
    assert out["text"].endswith("(Not on the page: d1, c1. Nothing wrote them.)")
    assert bus.log[-1]["reply"].startswith("[not run or sent back]\nBoth rows are up")
    assert chair.missing_rows("c1 and $d_2$ and p3/c4\n```actions\n[{\"propose\": \"forget\", \"row\": \"n9\"}]\n```", {"claims": [{"ref": "c1"}]}) == []


# ---- the row read before the server had stored it, and DeepSeek's own call markup shown ----

DSML = """

<｜DSML｜ calls>
<｜DSML｜ invoke name="page.write">
<｜DSML｜ parameter name="args" string="false">{"kind": "definition", "text": "A move replaces them by $\\\\gcd(m,n)$ and $\\\\operatorname{lcm}(m,n)/\\\\gcd(m,n)$."}</｜DSML｜ parameter>
</｜DSML｜ invoke>
<｜DSML｜ invoke name="page.do">
<｜DSML｜ parameter name="verb" string="true">formalise</｜DSML｜ parameter>
<｜DSML｜ parameter name="row" string="true">c1</｜DSML｜ parameter>
</｜DSML｜ invoke>
</｜DSML｜ calls>"""


def test_deepseeks_own_call_markup_is_read_as_calls_and_never_shown():
    from agents.tools import looks_like_calls, parse_calls
    calls = parse_calls(DSML, ("page.write", "page.do"))
    assert calls[0] == {"tool": "page.write", "args": {"kind": "definition", "text": "A move replaces them by $\\gcd(m,n)$ and $\\operatorname{lcm}(m,n)/\\gcd(m,n)$."}}
    assert calls[1] == {"tool": "page.do", "args": {"verb": "formalise", "row": "c1"}}
    assert looks_like_calls("<｜DSML｜ calls>\n<｜DSML｜ invoke name=\"nope\">") and not looks_like_calls("The DSML is a format.")


async def test_the_row_of_a_chairs_write_is_there_when_the_write_is_acknowledged(aiohttp_client, tmp_path, monkeypatch):
    from server import app as server_app
    real = server_app.broadcast

    async def slow(*a, **kw):                 # a browser on the hotspot takes its time: the agents read the page meanwhile
        await asyncio.sleep(0.2)
        return await real(*a, **kw)
    monkeypatch.setattr(server_app, "broadcast", slow)
    client = await aiohttp_client(server_app.make_app(pages_root=tmp_path, recogniser={}))
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    pages = []
    await agent.receive_json()
    for i in range(3):
        await agent.send_json({"board": "t", "page": "1", "t0": 1, "type": "text", "id": f"t-{i}", "via": "chair-ask", "chairId": "ch-1",
                               "author": "chair", "source": f"Let $N = {i}$.", "rowKind": "definition"})
        while (m := await agent.receive_json())["type"] != "ack" or m.get("id") != f"t-{i}":
            assert m["type"] != "error", m
        st = await (await client.get("/api/pages/t/1")).json()
        assert any(c["id"] == f"c-t-{i}" for c in st["claims"]), i
    await agent.close()
    for w in pages:
        await w.close()


def test_a_forgotten_row_named_as_history_is_not_sent_back_and_a_row_never_written_still_is():
    """The Chair names d1 and d2, forgotten earlier, as history; the check must not take them for rows it claims to have
    written, or the answers fill with defensive asides."""
    events = [{"type": "claim", "id": "c-d1", "kind": "definition", "prose": "x", "seq": 1}, {"type": "forget", "id": "f", "claimId": "c-d1", "seq": 2}]
    assert chair.missing_rows("You forgot d1 at 09:31; c1 still holds.", {"claims": [{"ref": "c1"}]}, "", events) == []
    assert chair.missing_rows("d1 and d9 are up.", {"claims": [{"ref": "c1"}]}, "", events) == ["d9"]
    assert chair.missing_rows("d1 is up.", {"claims": [{"ref": "c1"}]}) == ["d1"]       # without the history: as before


def test_a_task_that_starts_a_job_replies_at_once_and_follows_up(monkeypatch):
    """Asked to rewrite a question, the Chair never waits on the Genius's answer to it, or on any work it started: it
    replies, and the follow-up reports what came of it."""
    script = [call("page.ask", text="Determine all $a_1$ for which some partial product is an integer."),
              {"tag": "chair", "match": "", "reply": "q2 is the whole problem now; the Genius is answering it.", "once": True},
              {"tag": "chair", "match": "", "reply": "The Genius answered q2: exactly $a_1 \\ge 1$."}]
    llm = FakeLLM(script, Ledger())

    async def go():
        bus = Bus()
        bus.log.append(dict(say("Rewrite it as one question"), seq=len(bus.log) + 1, ts=5000, board="t", page="1"))
        out = await chair.turn(bus, llm, [bus.log[-1]], log=lambda *a: None)
        q = next(c for c in fold(bus.log)["claims"] if c.get("ref") == "q2")
        bus._put({"type": "reply", "id": "rp-1", "claimId": q["id"], "author": "genius", "mode": "answer", "outcome": "answered",
                  "restated": "r", "short": "exactly $a_1 \\ge 1$", "rounds": 1, "steps": [], "further": [], "objections": []})
        return bus, out, await chair.follow_up(bus, llm, out, log=lambda *a: None)
    bus, out, later = asyncio.run(go())
    assert "page_wait" not in llm.calls[0]["tools"] and '"page.wait"' not in llm.calls[0]["last"]
    assert out["started"][0]["verb"] == "ask" and not out["started"][0].get("wrote")      # watched: the driver follows it up
    # asked by the mathematician through the Chair: the question's answer is a job they asked for (R-65)
    tap = next(e for e in bus.log if e["type"] == "request")
    assert (tap["verb"], tap["by"], tap["claimId"]) == ("answer", "chair", out["started"][0]["claimId"])
    assert out["started"][0]["requestId"] == tap["id"]
    assert "ask on q2" in llm.calls[-1]["last"] and "exactly $a_1" in llm.calls[-1]["last"]
    assert later["text"].startswith("The Genius answered q2")


def test_a_question_of_a_turn_no_message_started_is_no_tap():
    """A follow-up is started by code: a question it writes has no request beside it, unless the mathematician wrote
    meanwhile and the task read it."""
    def asked(inbox):
        llm = FakeLLM([call("page.hint", rows=["q1"], text="Two-sided."), call("page.ask", text="Is it finite?"),
                       {"tag": "chair", "match": "", "reply": "q2 is asked."}], Ledger())

        async def go():
            bus, task = Bus(), chair.Task()
            task.inbox = inbox
            await chair.turn(bus, llm, [{"id": "followup-ch-1", "text": "Work ended", "seq": 10**12, "followup": True}],
                             followup="ch-1", task=task, log=lambda *a: None)
            return bus
        bus = asyncio.run(go())
        assert any(c.get("ref") == "q2" for c in fold(bus.log)["claims"])
        return [e["verb"] for e in bus.log if e["type"] == "request"]
    assert asked([]) == []
    assert asked([dict(say("Ask whether it is finite"), seq=9)]) == ["answer"]


def test_a_row_the_chair_writes_is_kept_whole_and_one_too_long_is_refused_not_cut(monkeypatch):
    """A row cut mid-formula would be formalised as cut: a long row is kept whole, one too long refused."""
    long = "Let $x_1, \\dots, x_n$ be reals. " * 30                       # about 950 characters
    script = [call("page.write", kind="claim", text=long.strip()), call("page.write", kind="claim", text="y" * 4500),
              {"tag": "chair", "match": "", "reply": "Done."}]
    llm = FakeLLM(script, Ledger())

    async def go():
        bus = Bus()
        bus.log.append(dict(say("Write it"), seq=len(bus.log) + 1, ts=5000, board="t", page="1"))
        await chair.turn(bus, llm, [bus.log[-1]], log=lambda *a: None)
        return bus
    bus = asyncio.run(go())
    rows = [c for c in fold(bus.log)["claims"] if c.get("proposedBy") == "chair"]
    assert len(rows) == 1 and rows[0]["prose"] == long.strip()
    assert "refused: the row is 4500 characters" in llm.calls[2]["last"]


def test_an_offer_is_kept_whole():
    text = "Finish the repairs: " + "x" * 700
    _, _, props, _ = chair.actions(f"Here.\n```actions\n[{{\"propose\": \"task\", \"text\": \"{text}\"}}]\n```", [])
    assert [p["text"] for p in props if p["kind"] == "task"] == [text]


def test_a_row_the_page_refuses_is_an_answer_to_the_chair_not_the_end_of_its_turn(monkeypatch):
    class Refusing(Bus):
        async def append(self, ev):
            if ev["type"] == "text":
                raise RuntimeError(f"server refused text {ev['id']}: an ask needs its question, at most 4000 characters")
            return await super().append(ev)
    script = [call("page.write", kind="claim", text="x"), {"tag": "chair", "match": "", "reply": "It was refused."}]
    llm = FakeLLM(script, Ledger())

    async def go():
        bus = Refusing()
        bus.log.append(dict(say("Write it"), seq=len(bus.log) + 1, ts=5000, board="t", page="1"))
        return await chair.turn(bus, llm, [bus.log[-1]], log=lambda *a: None)
    out = asyncio.run(go())
    assert "refused by the page: an ask needs its question" in llm.calls[1]["last"] and out["text"] == "It was refused."


def test_the_chair_may_prove_a_signed_statement_and_only_that(monkeypatch):
    """The Chair may Prove a signed and frozen statement, so a fix needs no tap from the mathematician; the proof is
    started in the follow-up, once the statement is signed."""
    script = [call("page.write", kind="claim", text="The identity of a finite group $G$ is unique."),
              call("page.do", verb="prove", row="c1"),
              call("page.do", verb="formalise", row="c1"),
              {"tag": "chair", "match": "", "reply": "c1 is being formalised; sign it and I will prove it.", "once": True},
              call("page.do", verb="prove", row="c1"),
              {"tag": "chair", "match": "", "reply": "c1 is being proved."}]
    llm = FakeLLM(script, Ledger())

    class Signing(Bus):
        async def formaliser(self, req):
            await super().formaliser(req)
            st = next(e for e in reversed(self.log) if e["type"] == "statement")
            self._put({"type": "signature", "id": f"sg-{len(self.log)}", "claimId": req["claimId"], "statementId": st["id"],
                       "author": "author1", "signer": "author1"})

    async def go():
        bus = Signing(readbacks=["$G$ has a unique identity."])
        bus.log.append(dict(say("Prove it"), seq=len(bus.log) + 1, ts=5000, board="t", page="1"))
        out = await chair.turn(bus, llm, [bus.log[-1]], log=lambda *a: None)
        await asyncio.gather(*bus.jobs)
        await chair.follow_up(bus, llm, out, log=lambda *a: None)
        return bus
    bus = asyncio.run(go())
    assert "refused: c1's current statement is not signed" in llm.calls[2]["last"]
    assert "started: prove on c1" in llm.calls[5]["last"]
    proves = [e for e in bus.log if e["type"] == "request" and e["verb"] == "prove"]
    assert len(proves) == 1 and proves[0]["by"] == "chair"


# ---- the Stop on a job's live line ----

async def stopping(monkeypatch, then):
    """The driver's loop on the page above (c-q is a question, so its answer starts unasked) with every Genius job running
    until it is stopped; `then(bus, started)` acts as the mathematician."""
    from agents import driver
    started = []

    async def forever(ctx, claim, *, verb, request_id=None):
        started.append(verb)
        await asyncio.sleep(100)
        return "answered"
    monkeypatch.setattr(driver, "work_genius", forever)
    bus = LoopBus()
    ctx = {"bus": bus, "log": lambda *a: None, "budgets": {"chair": {}, "genius": {}}, "llm_for": lambda role: FakeLLM([], Ledger())}
    loop = asyncio.create_task(driver.interactive_loop(ctx, [], idle=60, report={"claims": []}))
    try:
        await then(bus, started)
    finally:
        bus.log.append({"type": "closed", "reason": "test"})
        await asyncio.wait_for(loop, 5)
    return bus, started


async def test_a_stop_ends_a_job_no_tap_started(monkeypatch):
    """A question's own answer is started by no tap. A second tap on it waits behind it; a Stop ends it."""
    async def then(bus, started):
        await until(lambda: started == ["answer"], "the question's answer running")
        bus._put({"type": "request", "id": "rq-stop", "author": "author1", "claimId": "c-q", "verb": "answer", "stop": True})
        await until(lambda: any(e["type"] == "cancel" for e in bus.log), "the answer undone")
    bus, started = await stopping(monkeypatch, then)
    cancel = next(e for e in bus.log if e["type"] == "cancel")
    assert cancel["claimId"] == "c-q" and cancel["lane"] == "genius" and "rq-stop" in cancel["requestIds"]
    assert started == ["answer"], "the Stop started nothing"


ASKED = [{"type": "claim", "id": "c-t-1", "author": "server", "strokeIds": ["s-1"], "short": "chair-question", "kind": "question",
          "prose": "Assess the formalisations.", "proposedBy": "chair", "chairId": "ch-1"},
         {"type": "request", "id": "rq-t-1", "author": "chair", "by": "chair", "chairId": "ch-1", "claimId": "c-t-1", "verb": "answer"}]


async def test_a_question_asked_through_the_chair_is_answered_once_as_a_tap(monkeypatch):
    """The Chair's question comes with its request: the driver answers it with that request, once, so that the Librarian
    may look outside; and Ideas tapped meanwhile waits for the first answer, as on any question, and does not stop it."""
    from agents import driver
    ran, go_on = [], asyncio.Event()

    async def genius(ctx, claim, *, verb, request_id=None):
        if claim["id"] == "c-t-1":
            ran.append((verb, request_id))
            if verb == "answer":
                await go_on.wait()
        return "answered"
    monkeypatch.setattr(driver, "work_genius", genius)
    bus = LoopBus()
    for e in ASKED:
        bus._put(e)
    ctx = {"bus": bus, "log": lambda *a: None, "budgets": {"chair": {}, "genius": {}}, "llm_for": lambda role: FakeLLM([], Ledger())}
    loop = asyncio.create_task(driver.interactive_loop(ctx, [], idle=60, report={"claims": []}))
    try:
        await until(lambda: ran, "the answer running")
        bus._put({"type": "request", "id": "rq-ideas", "author": "author1", "claimId": "c-t-1", "verb": "ideas"})
        await asyncio.sleep(0.2)
        assert ran == [("answer", "rq-t-1")] and not [e for e in bus.log if e["type"] == "cancel"]
        go_on.set()
        await until(lambda: len(ran) == 2, "Ideas after the answer")
    finally:
        go_on.set()
        bus.log.append({"type": "closed", "reason": "test"})
        await asyncio.wait_for(loop, 5)
    assert ran == [("answer", "rq-t-1"), ("ideas", "rq-ideas")]


async def test_the_answer_to_a_question_asked_through_the_chair_may_look_outside(monkeypatch):
    """What the Genius is told of who asked: an answer with a request is asked for, one without is not (R-65)."""
    from agents import driver
    told = []

    async def answer(*a, asked=False, **kw):
        told.append(asked)
        return {"outcome": "answered", "rounds": 1}
    monkeypatch.setattr(driver.genius, "answer", answer)
    bus = LoopBus()
    ctx = {"bus": bus, "log": lambda *a: None, "budgets": {}, "llm_for": lambda role: None, "genius_slots": asyncio.Semaphore(1)}
    await driver.work_genius(ctx, {"id": "c-q"}, verb="answer", request_id="rq-t-1")
    await driver.work_genius(ctx, {"id": "c-q"}, verb="answer")
    assert told == [True, False]


async def test_stop_ends_the_answer_to_a_question_the_task_asked(monkeypatch):
    """Stop ends a Chair task and the jobs it started (R-104), the answer to its question among them."""
    script = [call("page.ask", text="Is the identity unique?"), {"tag": "chair", "match": "", "reply": "never reached", "delay": 30}]

    async def then(bus, llm):
        await until(lambda: len(llm.calls) >= 2, "the question asked, the reply still being written")
        await asyncio.sleep(0.2)                # its answer is running
        bus._put({"type": "stop", "id": "stop-1", "author": "author1", "sayIds": ["sy-1"]})
        await until(lambda: any(e["type"] == "cancel" for e in bus.log), "its answer undone")
    bus, _ = await in_the_loop(monkeypatch, script, then)
    tap = next(e for e in bus.log if e["type"] == "request")
    cancel = next(e for e in bus.log if e["type"] == "cancel")
    assert tap["verb"] == "answer" and cancel["requestIds"] == [tap["id"]] and cancel["lane"] == "genius"


async def test_a_stop_with_nothing_running_starts_nothing(monkeypatch):
    async def then(bus, started):
        await until(lambda: started == ["answer"], "the question's answer running")
        bus._put({"type": "request", "id": "rq-stop", "author": "author1", "claimId": "c-q", "verb": "test examples", "stop": True})
        await until(lambda: any(e["type"] == "cancel" for e in bus.log), "the stop withdrawn")
        await asyncio.sleep(0.2)
    bus, started = await stopping(monkeypatch, then)
    cancel = next(e for e in bus.log if e["type"] == "cancel")
    assert cancel["lane"] == "experimenter" and cancel["requestIds"] == ["rq-stop"]
    assert started == ["answer"] and not any(e["type"] == "cancel" and e["lane"] == "genius" for e in bus.log)
    assert not [r for r in fold(bus.log)["claims"][1]["record"]["requests"]], "nothing left asked for"



async def test_a_choice_of_definitions_makes_the_chair_speak_once_and_open(monkeypatch):
    """Two statements offer different replacements of one signed
    definition; the driver's loop has the Chair speak first, once for that set, its reply opening the conversation."""
    from agents import driver
    from tests.test_definition_rows import offer_page, ev as dev
    evs, offer = offer_page()
    other = {**offer, "decl": "def r (n : ℕ) : Prop := n = n", "hashes": {"r": "hother"}, "why": "simpler"}
    evs += [dev(type="claim", id="cc2", seq=6, strokeIds=["s"], short="nine", prose="r 9", kind="claim"),
            dev(type="statement", id="stc2", claimId="cc2", seq=7, name="CNineV1", theorem="claim_nine", readback="…", defs=[], offers=[other],
                lean=evs[-1]["lean"].replace("claim_four : r 4", "claim_nine : r 9"))]
    llm = FakeLLM([{"tag": "chair", "match": "", "reply": "Two offers replace d1 `r`; I recommend c… Which do you choose?"}], Ledger())
    bus = LoopBus()
    bus.log = [dict(e, seq=i + 1, ts=int(time.time() * 1000), board="t", page="1") for i, e in enumerate(evs)]
    ctx = {"bus": bus, "log": lambda *a: None, "budgets": {"chair": {}, "genius": {}}, "llm_for": lambda role: llm}
    loop = asyncio.create_task(driver.interactive_loop(ctx, [], idle=60, report={"claims": []}))
    try:
        await until(lambda: any(e["type"] == "chair" for e in bus.log), "the Chair's own turn")
        bus._put({"type": "view", "id": "v-1", "author": "w", "x0": 0, "y0": 0, "x1": 10, "y1": 10})      # the loop scans again
        await asyncio.sleep(0.3)
    finally:
        bus.log.append({"type": "closed", "reason": "test"})
        await asyncio.wait_for(loop, 5)
    replies = [e for e in bus.log if e["type"] == "chair"]
    assert len(replies) == 1 and replies[0]["situation"] == "offers:stc,stc2" and replies[0]["opens"] is True
    assert [p["kind"] for p in replies[0]["proposals"]] == ["offer", "offer", "task"]


def test_a_job_the_page_holds_is_an_answer_to_the_chair_not_the_end_of_its_turn(monkeypatch):
    """A Re-formalize on a row held by a pending change answers the Chair; it does not end its turn with a
    RuntimeError."""
    class Holding(Bus):
        async def append(self, ev):
            if ev["type"] == "request":
                raise RuntimeError(f"server refused request {ev['id']}: held: a change of `S` is pending, and this row uses it")
            return await super().append(ev)
    script = [call("page.write", kind="claim", text="x"), call("page.do", verb="formalise", row="c1"),
              {"tag": "chair", "match": "", "reply": "c1 is held."}]
    llm = FakeLLM(script, Ledger())

    async def go():
        bus = Holding()
        bus.log.append(dict(say("Formalise it"), seq=len(bus.log) + 1, ts=5000, board="t", page="1"))
        return await chair.turn(bus, llm, [bus.log[-1]], log=lambda *a: None)
    out = asyncio.run(go())
    assert "refused by the page: held: a change of `S` is pending" in llm.calls[2]["last"] and out["text"] == "c1 is held."


def test_a_report_without_tex_is_refused_to_the_chair_and_the_sources_go_when_asked_for():
    """The server refuses the Chair's report when there is no TeX (R-137); the Chair reads the refusal, with what to
    offer, and its report with sources true goes through."""
    class NoTex(Bus):
        async def append(self, ev):
            if ev["type"] == "report" and not ev.get("sources"):
                raise RuntimeError(f"server refused report {ev['id']}: no TeX on this computer, so a report would have "
                                   "no PDF: ./stevinctl setup tex installs it")
            return await super().append(ev)
    script = [call("page.do", verb="report"),
              call("page.do", verb="report", sources=True),
              {"tag": "chair", "match": "", "reply": "There is no TeX here; the report's sources are being written.", "once": True}]
    llm = FakeLLM(script, Ledger())

    async def go():
        bus = NoTex()
        bus.log.append(dict(say("Write the page up as a report"), seq=len(bus.log) + 1, ts=5000, board="t", page="1"))
        out = await chair.turn(bus, llm, [bus.log[-1]], log=lambda *a: None)
        return bus, out
    bus, out = asyncio.run(go())
    results = [c["last"] for c in llm.calls[1:3]]
    assert "refused: server refused report" in results[0] and "./stevinctl setup tex" in results[0] and "sources true" in results[0]
    assert "started: the report is written" in results[1]
    reports = [e for e in bus.log if e["type"] == "report"]
    assert len(reports) == 1 and reports[0]["sources"] is True


def own_row_turn(final):
    """A turn whose model writes a question with page.write and then, in its reply, names the new row (q2) in an action."""
    llm = FakeLLM([call("page.write", kind="question", text="Which works state that every finite group has a unique identity?"),
                   {"tag": "chair", "match": "", "reply": final}], Ledger())

    async def go():
        bus = Bus()
        bus.log.append(dict(say("Find out what the literature says about the identity of a finite group"), seq=len(bus.log) + 1,
                            ts=5000, board="t", page="1"))
        return bus, await chair.turn(bus, llm, [bus.log[-1]], log=lambda *a: None)
    return asyncio.run(go())


def test_a_proposal_on_a_row_the_turn_wrote_is_kept():
    """The actions of a reply are checked against the page as it stands after the reply, rows the turn wrote included."""
    bus, out = own_row_turn('I wrote the question as q2; a research task on it reads the literature.\n\n```actions\n'
                            '[{"propose": "research", "row": "q2", "question": "Is uniqueness stated in a textbook?"}]\n```')
    assert "is not on the page" not in out["text"], out["text"]
    assert [(p["kind"], p["row"]) for p in out["proposals"]] == [("research", "q2")]


def test_a_job_on_a_row_the_turn_wrote_is_started():
    bus, out = own_row_turn('I wrote the question as q2 and look in the literature.\n\n```actions\n[{"do": "literature", "row": "q2"}]\n```')
    assert "is not on the page" not in out["text"] and "I could not" not in out["text"], out["text"]
    q2 = next(c for c in fold(bus.log)["claims"] if c["ref"] == "q2")
    assert [(r["claimId"], r["by"]) for r in bus.log if r["type"] == "request" and r["verb"] == "literature"] == [(q2["id"], "chair")]


def test_the_follow_up_names_a_report_or_an_answer_and_never_restates_it():
    """R-65: what a row holds is read there; the follow-up says it is ready, names the row, and says it once."""
    text = chair.CHAIR_FOLLOWUP
    assert "never restate or rewrite in the conversation a research task's report or the Genius's answer" in text
    assert "say it once" in text


async def test_a_research_task_tapped_on_a_chair_proposal_is_followed_up_once_when_it_ends(monkeypatch):
    """The mathematician's tap on the Chair's research proposal starts the task; when it ends, the Chair follows it up
    once, told where the report is, whatever else runs on the row."""
    from agents import driver
    script = [{"tag": "chair", "match": "", "once": True,
               "reply": 'A research task on q1 reads the literature.\n\n```actions\n[{"propose": "research", "row": "q1"}]\n```'},
              {"tag": "chair", "match": "", "reply": "The report on q1 is ready."}]
    ran = []

    async def research_work(ctx, claim, *, request_id, told=None, request=None):
        ran.append(request_id)
        await ctx["bus"].append({"type": "literature", "id": "lt-r", "claimId": claim["id"], "author": "librarian", "requestId": request_id,
                                 "kind": "research", "verdict": "stated", "report": "Verdict: stated\n\n## Bottom line\n\nIt is unique [1].",
                                 "searched": [], "found": []})
        return "report written"
    monkeypatch.setattr(driver.research, "work", research_work)

    async def then(bus, llm):
        await until(lambda: any(e["type"] == "chair" for e in bus.log), "the Chair's reply")
        reply = next(e for e in bus.log if e["type"] == "chair")
        assert [p["kind"] for p in reply["proposals"]] == ["research"]
        bus._put({"type": "request", "id": "rq-tap", "author": "author1", "t0": int(time.time() * 1000), "claimId": "c-q", "verb": "research",
                  "via": "chair", "chairId": reply["id"], "proposal": reply["proposals"][0]["id"]})
        await until(lambda: sum(1 for e in bus.log if e["type"] == "chair") >= 2, "the follow-up", 10)
        await asyncio.sleep(0.5)                                   # and no second one
    bus, llm = await in_the_loop(monkeypatch, script, then)
    replies = [e for e in bus.log if e["type"] == "chair"]
    assert ran == ["rq-tap"] and len(replies) == 2 and replies[1]["followUp"] == replies[0]["id"]
    told = llm.calls[-1]["last"]
    assert "research on q1" in told and "its report is on the page, under q1's sources (verdict: stated); name it, do not restate it" in told
