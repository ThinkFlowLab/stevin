"""Races between agents (invariant 9): every race found is a test, as every exploit route is a
fixture. Each test states an interleaving exactly: a job or a `FakeLLM` reply waits on an event the test sets, so nothing
here depends on timing, a model, a kernel or a search service. Fast."""

import asyncio

from agents import page_lean as pl  # noqa: E402  (statements as code writes them: the page's files)
from agents import driver, kernel_client
from server.marks import lane_of


class Gate:
    """A job's body held at a point: `entered` counts who came, `peak` how many stood here at once, `release` lets them on."""

    def __init__(self):
        self.go = asyncio.Event()
        self.entered: list = []
        self.now = 0
        self.peak = 0

    async def hold(self, who=None):
        self.entered.append(who)
        self.now += 1
        self.peak = max(self.peak, self.now)
        await self.go.wait()
        self.now -= 1

    def release(self):
        self.go.set()


class Calls(list):
    """The events a bus appended, and the page's events when a job asks for them (`await bus.events()`)."""

    async def __call__(self):
        return list(self)


class PageBus:
    """A bus over a list of claims: the state as a job reads it."""

    def __init__(self, claims):
        self.claims = claims
        self.events = Calls()

    async def state(self):
        return {"claims": self.claims, "definitions": [], "settings": {}}

    async def append(self, ev):
        self.events.append(ev)
        return ev


def base_ctx(bus, **kw):
    return {"bus": bus, "log": lambda *a: None, "llm_for": lambda role: None, "budgets": {"formal": {"max_concurrent": 2}}, **kw}


def definition_row():
    return {"id": "d1", "kind": "definition", "place": 1, "ref": "d1", "short": "d", "leanName": "D", "prose": "D is a set."}


async def settle():
    for _ in range(20):
        await asyncio.sleep(0)


async def test_a1_two_jobs_formalise_one_definition_row_one_after_the_other(monkeypatch):
    """One lock for all jobs, not one in each job's copy of ctx, so that only one job writes d1."""
    row = definition_row()
    bus = PageBus([row, {"id": "c1", "kind": "claim", "place": 2, "short": "a"}, {"id": "c2", "kind": "claim", "place": 3, "short": "b"}])
    gate = Gate()

    async def work(ctx, cur, state, *, verb, rule, signer, progress):
        await gate.hold(cur["id"])
        cur.setdefault("record", {})["statement"] = {"id": "st"}
        return "awaiting signature"
    monkeypatch.setattr(driver, "work_definition", work)
    ctx = base_ctx(bus)

    async def job(cid):
        mine, _ = await driver.begin_told(ctx, {"id": cid})
        cur = next(c for c in bus.claims if c["id"] == cid)

        async def progress(*a, **k):
            pass
        return await driver.formalise_first(mine, cur, await bus.state(), kinds=("definition",), rule={}, signer=None, progress=progress)
    jobs = [asyncio.create_task(job("c1")), asyncio.create_task(job("c2"))]
    await settle()
    assert gate.now == 1, "the second job waits for the first"
    gate.release()
    assert sorted(map(len, await asyncio.gather(*jobs))) == [0, 1], "one job states the row, the other finds it stated"


async def test_b10_a_pages_jobs_share_the_tree_slots_and_the_trees():
    """The slot limit is per page as documented, not per job: the same copy bug as A1."""
    ctx = base_ctx(PageBus([]))
    a, _ = await driver.begin_told(ctx, {"id": "c1"})
    b, _ = await driver.begin_told(ctx, {"id": "c2"})
    assert driver.tree_slots(a) is driver.tree_slots(b)
    a["trees"]["c1"] = "a tree"
    assert b["trees"] == {"c1": "a tree"}, "a job sees another's tree"
    assert a["background"] is b["background"]


async def test_the_steps_of_a_job_share_its_repl_and_only_its_end_gives_it_back():
    """A step waiting for a REPL its own row holds would wait for ever; a step's end is not the job's."""
    class Kernel:
        takes_session = True

        def __init__(self):
            self.asked, self.released = [], []

        async def compile(self, source, names=None, *, session=None, waiting=None, **kw):
            self.asked.append(session)
            if len(self.asked) == 1:
                await waiting("another job is using it")
                await waiting(None)
            return {"ok": True}

        async def repls(self, **body):
            self.released.append(body)
    row = {"id": "c1", "kind": "claim", "place": 1, "short": "a"}
    kernel, bus = Kernel(), PageBus([row])
    ctx = {**base_ctx(bus), "kernel": kernel}
    job, told = await driver.begin_told(ctx, row, lane="genius")
    step, told_step = await driver.begin_told(job, row)
    other, _ = await driver.begin_told(ctx, row)
    await step["kernel"].compile("import Mathlib")
    await job["kernel"].compile("import Mathlib")
    await other["kernel"].compile("import Mathlib")
    a, b, c = kernel.asked
    assert a == b != c, "another job has another"
    said = [(e["lane"], e["text"]) for e in bus.events if e["type"] == "progress"]
    assert said == [("genius", "waiting for Lean: another job is using it"), ("genius", "Lean is free; going on")]
    await driver.end_told(job, row, told_step, lane="formal", verb="node", status="closed", seconds=1.0)
    assert kernel.released == []
    await driver.end_told(ctx, row, told, lane="genius", verb="prove", status="cancelled", seconds=1.0)
    assert kernel.released == [], "the job's end waits for no kernel"
    await kernel_client.given_back()
    assert kernel.released == [{"release": a}], "however it ended"


async def test_a_driver_says_every_minute_that_it_runs_and_goes_on_when_the_kernel_does_not_answer():
    said = []

    class Kernel:
        async def repls(self, **body):
            said.append(body)
            raise OSError("no kernel")
    t = asyncio.create_task(driver.stay_here(Kernel(), every=0.01))
    await asyncio.sleep(0.1)
    t.cancel()
    assert len(said) > 2 and len({b["driver"] for b in said}) == 1


async def test_a1_a_tap_on_a_definition_row_waits_for_the_job_stating_it(monkeypatch):
    """A tap on d1 and a claim's definitions first are one writer at a time, and the wait is on the row (invariant 8)."""
    row = definition_row()
    bus = PageBus([row])
    gate = Gate()

    async def work(ctx, cur, state, *, verb, rule, signer, progress):
        await gate.hold(cur["id"])
        return "awaiting signature"
    monkeypatch.setattr(driver, "work_definition", work)
    ctx = base_ctx(bus, kernel=None, ledger=None, oracles={})
    a = asyncio.create_task(driver.work_claim(ctx, {"id": "d1", "short": "d"}, verb="formalise"))
    b = asyncio.create_task(driver.work_claim(ctx, {"id": "d1", "short": "d"}, verb="reformalise"))
    await settle()
    assert gate.now == 1
    assert any("waiting" in (e.get("text") or "") for e in bus.events)
    gate.release()
    await asyncio.gather(a, b)


# the driver's loop, on the bus the Chair's tests use

async def in_loop(monkeypatch, then, *, rows=(), **works):
    from test_chair_task import LoopBus
    from agents import driver as d
    for k, v in works.items():
        monkeypatch.setattr(d, k, v)
    bus = LoopBus()
    for r in rows:
        bus._put(r)
    ctx = {"bus": bus, "log": lambda *a: None, "budgets": {"chair": {}, "genius": {}}, "llm_for": lambda role: None}
    loop = asyncio.create_task(d.interactive_loop(ctx, [], idle=60, report={"claims": []}))
    try:
        await asyncio.sleep(0.15)
        await then(bus, ctx)
    finally:
        bus.log.append({"type": "closed", "reason": "test"})
        await asyncio.wait_for(loop, 5)
    return bus


ROW = {"type": "claim", "id": "c-r", "author": "author1", "strokeIds": ["s-1"], "short": "r", "kind": "claim", "prose": "A claim."}


def request(rid, verb, **kw):
    return {"type": "request", "id": rid, "claimId": "c-r", "verb": verb, "author": "author1", **kw}


async def test_b2_the_drivers_own_request_is_no_second_tap(monkeypatch):
    """A dying plan's `ideas` must not undo the mathematician's running Ideas: it waits behind it, and runs."""
    from test_chair_task import until
    gate = Gate()
    ran = []

    async def genius(ctx, claim, *, verb, request_id=None):
        ran.append(request_id)
        if len(ran) == 1:
            await gate.hold()
        return "answered"

    async def then(bus, ctx):
        bus._put(request("rq-1", "ideas"))
        await until(lambda: gate.entered, "the mathematician's job")
        bus._put(request("rq-2", "ideas", author="formaliser", by="driver"))
        await asyncio.sleep(0.15)
        assert not any(e["type"] == "cancel" for e in bus.log), "the running job stands"
        gate.release()
        await until(lambda: len(ran) == 2, "the driver's own request, after it")
    await in_loop(monkeypatch, then, rows=[ROW], work_genius=genius)


async def test_c2_a_review_opened_again_stops_the_old_job_and_starts_one(monkeypatch):
    """Cancel then Revise: the job of the closed review stops, and the new opening starts one instead of undoing it."""
    from test_chair_task import until
    from agents import review as review_job
    runs = []
    gate = Gate()

    async def work(ctx, claim, *, request_id=None):
        runs.append(claim["id"])
        await gate.hold()
        return "reviewed"
    monkeypatch.setattr(review_job, "work", work)
    pending = [{"review": True, "reviewId": "rv-1", "clashes": [{"claimId": "c-r"}]}]

    async def then(bus, ctx):
        real = bus.state

        async def state():
            return {**(await real()), "pending": pending[0]}
        bus.state = state
        bus._put({"type": "say", "id": "sy-w", "author": "author1", "text": "wake"})
        await until(lambda: runs == ["c-r"], "the first review's job")
        pending[0] = {"review": True, "reviewId": "rv-2", "clashes": [{"claimId": "c-r"}]}
        bus._put({"type": "say", "id": "sy-w2", "author": "author1", "text": "wake"})
        await until(lambda: runs == ["c-r", "c-r"], "the second opening's job", s=3)
        gate.release()
    await in_loop(monkeypatch, then, rows=[ROW])


async def test_c1_a_review_closed_stops_its_job(monkeypatch):
    from test_chair_task import until
    from agents import review as review_job
    runs, ended = [], []

    async def work(ctx, claim, *, request_id=None):
        runs.append(1)
        try:
            await asyncio.sleep(100)
        except asyncio.CancelledError:
            ended.append(1)
            raise
    monkeypatch.setattr(review_job, "work", work)
    pending = [{"review": True, "reviewId": "rv-1", "clashes": [{"claimId": "c-r"}]}]

    async def then(bus, ctx):
        real = bus.state

        async def state():
            return {**(await real()), "pending": pending[0]}
        bus.state = state
        bus._put({"type": "say", "id": "sy-w", "author": "author1", "text": "wake"})
        await until(lambda: runs, "the review's job")
        pending[0] = None
        bus._put({"type": "say", "id": "sy-w2", "author": "author1", "text": "wake"})
        await until(lambda: ended, "the job stopped with its review")
    await in_loop(monkeypatch, then, rows=[ROW])


async def test_b6_a_hold_reaches_a_task_left_behind_by_a_stop(monkeypatch):
    from test_chair_task import until
    ended = []

    async def behind():
        try:
            await asyncio.sleep(100)
        except asyncio.CancelledError:
            ended.append("hold")
            raise

    async def then(bus, ctx):
        driver.in_background(ctx, behind())
        await asyncio.sleep(0.05)
        bus._put({"type": "halt", "id": "h-1", "author": "author1"})
        await until(lambda: ended, "the detached task stopped")
    await in_loop(monkeypatch, then)


async def test_f2_a_reset_cuts_the_detached_task_too(monkeypatch):
    from test_chair_task import until
    ended = []

    async def behind():
        try:
            await asyncio.sleep(100)
        except asyncio.CancelledError:
            ended.append("reset")
            raise

    async def then(bus, ctx):
        real = bus.state
        driver.in_background(ctx, behind())
        await asyncio.sleep(0.05)

        async def state():
            return {**(await real()), "history": {"resets": [{"id": "rs-1", "seq": 10 ** 9, "toCommit": "k1"}]}}
        bus.state = state
        bus._put({"type": "say", "id": "sy-w", "author": "author1", "text": "wake"})
        await until(lambda: ended, "the detached task cut")
    await in_loop(monkeypatch, then)


def test_d3_a_definition_row_may_not_declare_a_name_another_row_owns():
    """d3 defines D(X); its job does not declare d1's and d2's names and say it defines those."""
    from agents import definitions
    state = {"definitions": [], "claims": [
        {"id": "d1", "ref": "d1", "kind": "definition", "leanName": "anB"},
        {"id": "d2", "ref": "d2", "kind": "definition", "leanNames": ["exactCovering", "cover"]},
        {"id": "d3", "ref": "d3", "kind": "definition"}]}
    why = definitions.names_of_others("def anB := 1\ndef exactCovering := 2", [], "d3", state)
    assert "d1" in why and "d2" in why
    assert definitions.names_of_others("def D := 1", [], "d3", state) is None
    assert definitions.names_of_others("def anB := 2", ["anB"], "d3", state) is None, "a row's own name: a clash, the mathematician's"


def sign_page():
    from test_chair_task import Bus
    bus = Bus()
    for i in (1, 2):
        bus._put({"type": "statement", "id": f"st{i}", "claimId": "c-q", "author": "formaliser", "version": i, "name": f"N{i}",
                  "theorem": "q", "lean": "theorem q : True := by\n  sorry\n", "readback": "r", "preambleDecls": 0})
    from server.store import fold
    return fold(bus.log), {e["id"]: e for e in bus.log if e["type"] == "statement"}


def test_d1_a_signature_names_the_rows_newest_statement():
    from server import defs
    state, sts = sign_page()
    assert "stated again" in defs.sign_refusal(state, {"type": "signature", "claimId": "c-q", "statementId": "st1"}, sts)
    assert defs.sign_refusal(state, {"type": "signature", "claimId": "c-q", "statementId": "st2"}, sts) is None


async def test_a6_the_chair_formalises_a_plans_step_through_its_parent():
    """Two steps asked for: one job, on the parent."""
    from agents import chair
    from agents.ledger import Ledger
    from agents.llm import FakeLLM
    from test_chair_task import Bus, call, say

    class Plan(Bus):
        async def state(self):
            st = await Bus.state(self)
            for c in st["claims"]:
                if c["id"] == "c-q":                # the parent, not stated, its plan the reply rp-1
                    c.update(kind="claim")
                    c["record"]["plan"] = {"replyId": "rp-1"}
                    notes = [{"lane": "formal"}] if any(e["type"] == "request" for e in self.log) else []
                    c["record"]["notes"] = notes
            return st
    bus = Plan()
    for i in (1, 2):
        bus._put({"type": "claim", "id": f"c-s{i}", "author": "server", "strokeIds": ["s-2"], "short": f"s{i}", "kind": "claim", "prose": f"Step {i}."})

    real = bus.state

    async def state():
        st = await real()
        for c in st["claims"]:
            if c["id"].startswith("c-s"):
                c.update(planOf="c-q", replyId="rp-1")
        return st
    bus.state = state
    st = await bus.state()
    refs = {c["id"]: c["ref"] for c in st["claims"]}
    llm = FakeLLM([call("page.do", verb="formalise", row=refs["c-s1"]), call("page.do", verb="formalise", row=refs["c-s2"]),
                   {"tag": "chair", "match": "", "reply": "Formalising."}], Ledger())
    sy = bus._put(say("Formalise the steps"))
    await chair.turn(bus, llm, [sy], log=lambda *a: None)
    reqs = [e for e in bus.log if e["type"] == "request"]
    assert [(r["claimId"], r["verb"]) for r in reqs] == [("c-q", "formalise")]


async def test_c3_the_review_reads_the_row_as_it_stands_when_it_reaches_it(monkeypatch):
    """A formal job states c2 while the review works on c1: the review restates from c2's newest, not its first snapshot."""
    from agents import review
    st = lambda sid, cid, seq: {"type": "statement", "id": sid, "claimId": cid, "seq": seq, "defs": []}

    class Bus:
        def __init__(self):
            self.log = [{"type": "commit", "auto": True, "clash": True, "upTo": 5}, st("a", "c1", 1), st("b1", "c2", 2)]

        async def state(self):
            return {"pending": {"review": True, "clashes": [], "reach": ["c1", "c2"]}, "definitions": [],
                    "claims": [{"id": "c1"}, {"id": "c2"}]}

        async def events(self):
            return list(self.log)

        async def append(self, ev):
            return ev
    bus = Bus()
    seen = []

    async def restate(ctx, row, latest, rows, table, p, *, version, request_id=None):
        seen.append(latest["id"])
        bus.log.append(st("b2", "c2", 9))           # meanwhile, on the formal lane
        return None
    monkeypatch.setattr(review, "restate", restate)
    ctx = {"bus": bus, "kernel": None, "llm_for": lambda r: None, "log": lambda *a: None}
    await review.work(ctx, {"id": "c1"})
    assert seen == ["a", "b2"]


# W2: the register of work

def test_w2_the_block_says_what_else_runs_and_is_empty_alone():
    from agents import context
    assert context.at_work_block() == ""
    reg = {("c1", "formal"): {"ref": "c1", "agent": "Formaliser", "verb": "formalise", "since": 0},
           ("c2", "genius"): {"ref": "c2", "agent": "Genius", "verb": "ideas", "since": 1}}
    a, b = context.AT_WORK.set(reg), context.MY_WORK.set(("c1", "formal"))
    try:
        block = context.at_work_block()
        assert "c2: Genius, ideas" in block and "c1:" not in block
        assert "At work on this page" in context.page_context({"id": "x"}, [])
        reg.update({(f"c{i}", "formal"): {"ref": f"c{i}", "agent": "Formaliser", "verb": "formalise", "since": i} for i in range(3, 40)})
        long = context.at_work_block()
        assert len(long) <= context.AT_WORK_BLOCK + 20 and "more" in long
    finally:
        context.AT_WORK.reset(a), context.MY_WORK.reset(b)


async def test_w2_a_job_is_on_the_register_while_it_runs_and_sees_the_others(monkeypatch):
    from test_chair_task import until
    from agents import context
    gate = Gate()
    seen = {}

    async def genius(ctx, claim, *, verb, request_id=None):
        if claim["id"] == "c-r":                # the page's own question is answered unasked, as its own job
            seen["me"] = context.MY_WORK.get()
            await gate.hold()
        return "answered"

    async def experiment(ctx, claim, *, verb, request_id=None):
        seen["lines"] = context.at_work_lines()
        return "done"

    async def then(bus, ctx):
        bus._put(request("rq-1", "ideas"))
        await until(lambda: gate.entered, "the job")
        assert ctx["at_work"][("c-r", lane_of("ideas"))]["verb"] == "ideas"
        bus._put(request("rq-2", "test examples"))
        await until(lambda: "lines" in seen, "the second job")
        assert any("ideas" in x for x in seen["lines"]) and seen["me"] == ("c-r", lane_of("ideas"))
        gate.release()
        await until(lambda: ("c-r", lane_of("ideas")) not in ctx["at_work"], "off the register")
    await in_loop(monkeypatch, then, rows=[ROW], work_genius=genius, work_experiment=experiment)


async def test_e3_the_chair_is_refused_on_a_row_a_job_produces_with_no_note_on_it():
    """formalise_first writes no note on d1: until the register the Chair read d1 as free."""
    from agents import context
    assert context.row_busy({"d1"}) is None
    reg = {("c1", "formal"): {"ref": "c1", "agent": "Formaliser", "verb": "formalise", "rows": ["d1"]}}
    t = context.AT_WORK.set(reg)
    try:
        assert "c1" in context.row_busy({"d1"}, "formal")
        assert context.row_busy({"d1"}, "genius") is None
    finally:
        context.AT_WORK.reset(t)


# W3: definitions checked at the write; first write wins

class Pad:
    """A page whose definitions other jobs change between a job's read and its write."""

    def __init__(self, table=()):
        self.table = list(table)
        self.claims = []
        self.events = []

    async def state(self):
        return {"claims": self.claims, "definitions": self.table}

    async def append(self, ev):
        self.events.append(ev)
        if ev["type"] == "statement" and ev.get("definition"):
            self.table.append({"claimId": ev["claimId"], "ref": "d9", "name": ev["decls"][0], "signed": None,
                               "latest": {"statementId": ev["id"], "decl": ev["decl"], "decls": ev["decls"], "hashes": ev.get("hashes") or {}, "uses": {}}})
        return ev


def proposal(name, decl, h):
    return {"defines": name, "names": [name], "decls": [name], "decl": decl, "hashes": {name: h}, "lean": decl, "uses": {}, "rowId": None}


def theirs(name, decl, h):
    return {"claimId": "d-them", "ref": "d1", "name": name, "signed": None,
            "latest": {"statementId": "st-them", "decl": decl, "decls": [name], "hashes": {name: h}, "uses": {}}}


def statement_with(*proposed):
    lean = "import Mathlib\n\nnamespace Page\n\n-- statement\ntheorem c : True := by\n  sorry\n\nend Page\n"
    return {"lean": lean, "proposed": list(proposed), "defs": [{"proposed": p["defines"]} for p in proposed], "audit": [], "gaps": [], "model": "m"}


def llm_for_tests(*script):
    from agents.ledger import Ledger
    from agents.llm import FakeLLM
    return FakeLLM(list(script), Ledger(), fallback="read back")


def test_w3_a_name_or_a_term_taken_meanwhile_is_a_collision():
    from agents import definitions as d
    rows = d.available([theirs("D", "def D := 1", "h1")])
    assert d.collisions(rows, [proposal("E", "def E := 2", "h2")]) == []
    assert d.collisions(rows, [proposal("D", "def D := 1", "h1")])[0]["same"] is True
    assert d.collisions(rows, [proposal("D", "def D := 2", "h2")])[0]["same"] is False
    twin = d.collisions(rows, [proposal("F", "def F := 1", "h1")])[0]
    assert twin["as"] == "D", "the same term under another name"


async def test_w3_the_first_write_wins_and_the_later_job_writes_no_row(monkeypatch):
    """A3: two jobs read an empty table, both propose `D`; the job finishing later reuses the row and restates by code."""
    from agents import definitions, formaliser
    bus = Pad()
    bus.table.append(theirs("D", "def D := 1", "h1"))        # written after this job read
    calls = []

    async def check(kernel, lean, d, theorem, kind, **kw):
        calls.append(lean)
        return {"lean": lean, "proposed": [], "defs": [{"claimId": "d-them", "statementId": "st-them", "ref": "d1"}], "audit": [], "gaps": []}, None
    monkeypatch.setattr(formaliser, "check_statement", check)
    token = definitions.PAGE_DEFS.set({"table": [], "prose": []})
    try:
        got, defs = await formaliser.settled(bus, llm_for_tests(), None, {"id": "c1", "short": "c"}, statement_with(proposal("D", "def D := 2", "h2")),
                                             [], theorem="c")
    finally:
        definitions.PAGE_DEFS.reset(token)
    assert not [e for e in bus.events if e["type"] == "claim"], "no second row"
    assert "def D" not in calls[0] and "theorem c" in calls[0]
    assert defs == [{"claimId": "d-them", "statementId": "st-them"}]


async def test_w3_a_statement_that_fails_on_the_winner_gets_one_call(monkeypatch):
    from agents import definitions, formaliser
    bus = Pad([theirs("D", "def D := 1", "h1")])
    asked = []

    async def check(kernel, lean, d, theorem, kind, **kw):
        return None, "type mismatch"

    async def one(llm, kernel, claim, context, theorem, **kw):
        asked.append(kw["reason"])
        return {"lean": "x", "proposed": [], "defs": [], "audit": [], "gaps": []}
    monkeypatch.setattr(formaliser, "check_statement", check)
    monkeypatch.setattr(formaliser, "_one_statement", one)
    token = definitions.PAGE_DEFS.set({"table": [], "prose": []})
    try:
        await formaliser.settled(bus, llm_for_tests(), None, {"id": "c1", "short": "c"}, statement_with(proposal("D", "def D := 2", "h2")), [], theorem="c")
    finally:
        definitions.PAGE_DEFS.reset(token)
    assert len(asked) == 1 and "`D` is now d1's" in asked[0] and "type mismatch" in asked[0]


async def test_w3_two_jobs_proposing_one_name_write_one_row(monkeypatch):
    """Both past their read; the lock and the read at the write make it one row, whichever comes first."""
    from agents import definitions, formaliser

    async def check(kernel, lean, d, theorem, kind, **kw):
        return {"lean": lean, "proposed": [], "defs": [], "audit": [], "gaps": []}, None
    monkeypatch.setattr(formaliser, "check_statement", check)
    bus = Pad()
    definitions.PAGE_LOCK.set(asyncio.Lock())

    async def job(cid, decl, h):
        definitions.PAGE_DEFS.set({"table": [], "prose": []})
        return await formaliser.settled(bus, llm_for_tests(), None, {"id": cid, "short": cid}, statement_with(proposal("D", decl, h)), [], theorem=cid)
    await asyncio.gather(job("a", "def D := 1", "h1"), job("b", "def D := 2", "h2"))
    assert len([e for e in bus.events if e["type"] == "claim"]) == 1


async def test_a5_a_row_stated_meanwhile_is_not_stated_twice():
    from agents import formaliser
    bus = PageBus([{"id": "c1", "record": {"statement": {"id": "st", "version": 1}}}])
    assert (await formaliser.written_meanwhile(bus, {"id": "c1"}, 1))["id"] == "st"
    assert await formaliser.written_meanwhile(bus, {"id": "c1"}, 2) is None


def test_a2_a_statement_on_a_version_that_lost_is_found():
    table = [{"claimId": "d1", "signed": {"statementId": "st-win"}}]
    row = lambda sid, **kw: {"id": "c1", "statementId": "s", "marks": ["open"],
                             "record": {"statement": {"id": "s", "defs": [{"claimId": "d1", "statementId": sid}]}}, **kw}
    assert driver.on_a_lost_version(row("st-lost"), {"definitions": table})
    assert not driver.on_a_lost_version(row("st-win"), {"definitions": table})
    assert not driver.on_a_lost_version(row("st-lost", signedStatementId="s"), {"definitions": table}), "a signed statement is frozen"
    assert not driver.on_a_lost_version(row("st-lost", marks=["proved"]), {"definitions": table})


def test_w3_an_offer_on_a_row_not_signed_writes_its_lean_and_opens_no_review():
    from server import review
    d = {"claimId": "d1", "signed": None, "latest": {"statementId": "st-old"}}
    offer = {"name": "S", "decl": "def S := 2", "replaces": {"claimId": "d1", "statementId": "st-old"}}
    st = {"id": "st-c", "claimId": "c1", "offers": [offer]}
    assert review.offer_state(offer, "st-c", [d]) == "offered"
    made = review.offer_events({"definitions": [d]}, {"st-c": st, "st-old": {"claimId": "d1", "version": 1}},
                               {"statementId": "st-c", "claimId": "c1", "offer": 0})
    assert [e["type"] for e in made] == ["statement"]
    assert review.offer_state(offer, "st-c", [{**d, "latest": {"statementId": "st-new", "offerOf": {"statementId": "st-c"}}}]) == "in review"
    assert review.offer_state(offer, "st-c", [{**d, "latest": {"statementId": "st-other"}}]) == "outdated"


# W4: what a write was based on

async def test_d2_a_tap_that_saw_nothing_running_is_no_second_tap(monkeypatch):
    from test_chair_task import until
    gate = Gate()
    ran = []

    async def genius(ctx, claim, *, verb, request_id=None):
        if claim["id"] == "c-r":
            ran.append(request_id)
            await gate.hold()
        return "answered"

    async def then(bus, ctx):
        bus._put(request("rq-1", "ideas"))
        await until(lambda: ran, "the job")
        bus._put(request("rq-2", "ideas", seen={"statementId": None, "lanes": []}))      # another tab
        await until(lambda: any(e["type"] == "cancel" and e["requestIds"] == ["rq-2"] for e in bus.log), "the tap refused")
        assert len(ran) == 1 and not [e for e in bus.log if e["type"] == "cancel" and "rq-1" in e["requestIds"]], "the job stands"
        assert any("tap again to stop" in (e.get("text") or "") for e in bus.log)
        bus._put(request("rq-3", "ideas", seen={"lanes": [lane_of("ideas")]}))           # a tap that saw it: a stop
        await until(lambda: any(e["type"] == "cancel" and "rq-1" in e["requestIds"] for e in bus.log), "the stop")
    await in_loop(monkeypatch, then, rows=[ROW], work_genius=genius)


async def test_d6_two_verbs_wait_their_turn(monkeypatch):
    from test_chair_task import until
    gate = Gate()
    ran = []

    async def genius(ctx, claim, *, verb, request_id=None):
        if claim["id"] == "c-r":
            ran.append(verb)
            if verb == "ideas" and len(ran) == 1:
                await gate.hold()
        return "answered"

    async def then(bus, ctx):
        bus._put(request("rq-1", "ideas", author="formaliser", by="driver"))
        await until(lambda: ran == ["ideas"], "the first")
        bus._put(request("rq-2", "try harder", author="formaliser", by="driver"))
        await asyncio.sleep(0.1)
        bus._put(request("rq-3", "ideas", author="formaliser", by="driver"))
        await asyncio.sleep(0.15)
        gate.release()
        await until(lambda: len(ran) == 3, "both waiting verbs ran")
    await in_loop(monkeypatch, then, rows=[ROW], work_genius=genius)


def undo_log():
    from test_chair_task import Bus
    bus = Bus()
    t = 100
    for sid, cid, job in (("st-1", "c-q", "jb-other"), ("st-2", "c-q", "jb-mine")):
        bus._put({"type": "statement", "id": sid, "claimId": cid, "author": "formaliser", "version": 1, "name": sid.replace("-", "V").upper(), "theorem": "q", "t0": t,
                  "lean": "theorem q : True := by\n  sorry\n", "readback": "r", "preambleDecls": 0, "job": job})
    return bus


def test_d5_an_undo_takes_back_its_own_job_and_nothing_signed():
    from server.store import withdrawn
    bus = undo_log()
    cancel = {"type": "cancel", "id": "cn", "claimId": "c-q", "lane": "formal", "requestIds": [], "since": 50, "t0": 200, "job": "jb-mine"}
    out = withdrawn(bus.log + [cancel])
    assert "st-2" in out and "st-1" not in out, "the other job's statement in the same window stands"
    signed = {"type": "signature", "id": "sg", "claimId": "c-q", "statementId": "st-2"}
    assert "st-2" not in withdrawn(bus.log + [signed, cancel])


def test_d5_a_log_from_before_keeps_the_rule_of_the_clock():
    from server.store import withdrawn
    bus = undo_log()
    for e in bus.log:
        e.pop("job", None)
    cancel = {"type": "cancel", "id": "cn", "claimId": "c-q", "lane": "formal", "requestIds": [], "since": 50, "t0": 200}
    assert {"st-1", "st-2"} <= withdrawn(bus.log + [cancel])


async def test_d7_a_jobs_evidence_and_reply_name_the_statement_they_are_about():
    from agents.told import CostBus, Told
    written = []

    class Inner:
        async def append(self, ev):
            written.append(ev)
            return ev
    told = Told(job="jb-1", statement="st-1")
    bus = CostBus(Inner(), told)
    await bus.append({"type": "evidence", "id": "ev"})
    await bus.append({"type": "reply", "id": "rp"})
    await bus.append({"type": "progress", "id": "pg"})
    assert [e.get("statementId") for e in written] == ["st-1", "st-1", None] and all(e["job"] == "jb-1" for e in written)


def test_d7_evidence_about_an_earlier_statement_says_so():
    from server.store import fold
    from test_chair_task import Bus
    bus = Bus()
    for i in (1, 2):
        bus._put({"type": "statement", "id": f"st{i}", "claimId": "c-q", "author": "formaliser", "version": i, "name": f"N{i}", "theorem": "q",
                  "lean": "theorem q : True := by\n  sorry\n", "readback": "r", "preambleDecls": 0})
    bus._put({"type": "evidence", "id": "ev", "claimId": "c-q", "author": "experimenter", "purpose": "examples", "status": "agrees", "text": "t",
              "sandbox": {}, "statementId": "st1"})
    row = next(c for c in fold(bus.log)["claims"] if c["id"] == "c-q")
    assert row["record"]["evidence"][0]["earlier"] is True


async def test_d4_a_replayed_event_is_acknowledged_and_not_applied(tmp_path):
    from aiohttp.test_utils import TestClient, TestServer
    from server.app import make_app
    async with TestClient(TestServer(make_app(pages_root=tmp_path, recogniser={}))) as client:
        ws = await client.ws_connect("/ws?board=t&page=1")
        await ws.receive_json()
        ev = {"type": "say", "id": "sy-1", "board": "t", "page": "1", "author": "author1", "t0": 1, "text": "hello", "source": "keyboard"}
        await ws.send_json(ev)
        first = await ws.receive_json()
        await ws.send_json(ev)
        second = await ws.receive_json()
        assert first["type"] == "ack" and second["type"] == "ack" and second["seq"] == first["seq"] and second.get("kept")
        state = await (await client.get("/api/pages/t/1")).json()
        assert [e["id"] for e in state["thread"]].count("sy-1") == 1


async def test_d6_a_signature_behind_a_running_job_resumes_its_verb_after_it(monkeypatch):
    """A signature landing during its row's job: the verb it resumes waits on the list and runs after the job."""
    from test_chair_task import until
    gate = Gate()
    ran = []
    st = {"type": "statement", "id": "st-1", "claimId": "c-r", "author": "formaliser", "version": 1, "name": "CRV1", "theorem": "r",
          "readback": "r", "preambleDecls": 0, "lean": "import Mathlib\n\ntheorem r : True := by\n  sorry\n"}

    async def work(ctx, claim, *, verb, **kw):
        ran.append(verb)
        if len(ran) == 1:
            await gate.hold()
        return "proved"

    async def then(bus, ctx):
        bus._put(request("rq-1", "prove"))
        await until(lambda: ran, "the job")
        bus._put(st)
        bus._put({"type": "signature", "id": "sg-1", "author": "author1", "claimId": "c-r", "statementId": "st-1", "signer": "author1", "prove": True})
        await asyncio.sleep(0.15)
        gate.release()
        await until(lambda: len(ran) == 2, "the resumed verb")
    await in_loop(monkeypatch, then, rows=[ROW], work_claim=work)


# W5: the Chair says what is true

def test_e1_what_landed_during_a_turn_is_said_under_the_reply():
    from agents import chair
    from test_chair_task import Bus
    bus = Bus()
    begun = bus.log[-1]["seq"]
    bus._put({"type": "signature", "id": "sg", "author": "author1", "claimId": "c-q", "statementId": "st", "signer": "author1"})
    late = chair.overtaken(bus.log, begun, set())
    assert late.startswith("Since I began:") and "signed" in late
    assert chair.overtaken(bus.log, begun, {"c-q"}) == "", "a row of its own job is the follow-up's"
    assert chair.overtaken(bus.log, bus.log[-1]["seq"], set()) == ""


async def test_e2_a_tap_the_driver_left_is_not_reported_as_started(monkeypatch):
    from test_chair_task import until
    from agents import chair, context
    from agents.ledger import Ledger
    gate = Gate()
    out = {}

    async def attack(ctx, claim, *, request_id=None):
        if claim["id"] == "c-r":
            await gate.hold()
        return "answered"

    async def then(bus, ctx):
        bus._put(request("rq-1", "attack"))
        await until(lambda: gate.entered, "the mathematician's job")
        monkeypatch.setattr(chair, "row_busy", lambda *a: None)     # the guard read the row before the lane became busy
        ref = next(c for c in (await bus.state())["claims"] if c["id"] == "c-r")["ref"]
        from test_chair_task import call, say
        from agents.llm import FakeLLM
        llm = FakeLLM([call("page.do", verb="attack", row=ref), {"tag": "chair", "match": "", "reply": "Attacking."}], Ledger())
        context.TAP_ANSWERS.set(ctx["tap_answers"])     # as the Chair's turn inherits it, as a task of the driver's loop
        rec = await chair.turn(bus, llm, [bus._put(say("Attack it"))], log=lambda *a: None)
        out["reply"] = rec
        gate.release()
    bus = await in_loop(monkeypatch, then, rows=[ROW], work_attack=attack)
    assert not out["reply"].get("started"), "not reported as started"
    assert any(e["type"] == "cancel" and e.get("author") == "driver" for e in bus.log)


# W7: review, branches and late writes

def test_f1_a_reset_of_main_takes_nothing_a_branch_inherited():
    from server import history
    def e(seq, id, **kw):
        return {"seq": seq, "id": id, "type": "claim", **kw}
    log = [e(1, "a"), e(2, "b"),
           {"seq": 3, "id": "k1", "type": "commit", "upTo": 1, "branch": "main"},
           {"seq": 4, "id": "k2", "type": "commit", "upTo": 2, "branch": "main"},
           {"seq": 5, "id": "br", "type": "branch", "name": "side", "fromCommit": "k2"},
           {"seq": 6, "id": "rs", "type": "reset", "toCommit": "k1"}]
    assert "b" not in [x["id"] for x in history.visible(log, "main")], "main went back"
    assert "b" in [x["id"] for x in history.visible(log, "side")], "the branch keeps what it inherited"


def test_f3_a_late_write_to_a_gone_page_writes_nothing(tmp_path):
    from server.store import PageStore
    store = PageStore(tmp_path, "t", "1")
    store.append({"type": "say", "id": "sy", "text": "hello"})
    store.path.rename(tmp_path / "moved")
    store.closed = True
    store.append({"type": "say", "id": "sy2", "text": "late"})
    assert not store.path.exists()


async def test_f4_a_gate_reads_the_branch_of_the_socket(tmp_path):
    """A row on a branch only: an adopt on it from that branch's socket finds it; main does not have it."""
    from aiohttp.test_utils import TestClient, TestServer
    from server import app as srv
    from server.store import PageStore
    store = PageStore(tmp_path, "t", "1")

    class Spy:
        board, page = "t", "1"
        events: list = []

        def __init__(self):
            self.asked = []

        def state(self, branch="main"):
            self.asked.append(branch)
            return {"claims": [], "strokes": []}
    spy = Spy()
    assert srv.adopted_claim(spy, {"claimId": "c", "replyId": "r", "branch": "side"}) and spy.asked == ["side"]


def test_f5_a_report_is_built_as_of_the_moment_it_read():
    from server.app import as_of
    events = [{"seq": 1}, {"seq": 2}, {"seq": 3}]
    assert [e["seq"] for e in as_of(events, {"asOf": 2})] == [1, 2]
    assert len(as_of(events, {})) == 3


def accepted(tmp_path, monkeypatch, refused):
    from server import app as srv
    from server.store import PageStore
    store = PageStore(tmp_path, "t", "1")
    monkeypatch.setattr(srv.page_review, "accept_events", lambda *a, **k: [
        {"type": "commit", "id": "k1", "upTo": 0},
        {"type": "signature", "id": "sg", "claimId": "c", "statementId": "st", "signer": "carried", "carried": "st0"}])
    monkeypatch.setattr(srv.page_defs, "sign_refusal", lambda *a: "waits for d1" if refused else None)
    written = srv.accept_effect(store, {"type": "review", "action": "accept", "author": "w"}, "main")
    return [e["type"] for e in written]


def test_c5_accepts_effect_has_no_await_in_it():
    """Written in the step of the accept: no tap can land between its gate and its effect."""
    import inspect
    from server import app as srv
    assert not inspect.iscoroutinefunction(srv.accept_effect)


def test_c4_a_carried_signature_passes_the_sign_gates(tmp_path, monkeypatch):
    assert accepted(tmp_path, monkeypatch, True) == ["commit"], "no signature past gate 3"
    assert accepted(tmp_path / "b", monkeypatch, False) == ["commit", "signature"]


# W8: shared resources

def test_g2_a_certificate_of_another_text_is_refused():
    from agents.kernel_client import other_challenge, sha16
    text = "theorem a : True := by\n  sorry"
    good = {"accepted": True, "env": {"challengeSha": sha16(text + "\n")}}
    assert other_challenge(good, text, "k")["accepted"] is True
    bad = other_challenge({"accepted": True, "env": {"challengeSha": "0" * 16}}, text, "k")
    assert bad["accepted"] is False and "another text" in bad["log"]
    assert other_challenge({"accepted": True}, text, "k")["accepted"] is True, "a kernel that does not say"


async def test_g3_a_frozen_run_gives_its_token_back_and_takes_one_again(tmp_path):
    from kernel.pool import LeanPool
    pool = LeanPool(tmp_path, 1, poll_s=0.01)
    other = LeanPool(tmp_path, 1, poll_s=0.01)
    held, go = asyncio.Event(), asyncio.Event()

    async def run():
        async with pool.token():
            held.set()
            await go.wait()
    task = asyncio.create_task(run())
    await held.wait()
    assert other._try() is None, "the token is taken"
    assert pool.suspend() == 1
    async with other.token():                   # another account runs during this one's hold
        back = asyncio.create_task(pool.resume())
        await asyncio.sleep(0.03)
        assert not back.done(), "the thaw waits for a token"
    await back
    assert other._try() is None, "held again"
    go.set()
    await task
    assert other._try() is not None


def test_g1_calls_in_flight_near_the_limit_wait(monkeypatch):
    import importlib
    monkeypatch.setenv("UPSTREAM", "https://openrouter.ai/api")     # the proxy reads its configuration at import
    monkeypatch.setenv("API_TOKEN", "x")
    broker = importlib.import_module("proxy.broker")
    state = broker.State.__new__(broker.State)
    import threading
    state.lock = threading.RLock()
    state.apps = {"a": {"budget_usd": 1.0, "used": {"cost": 0.9, "requests": 9}}}
    state.inflight = {}
    assert not state.crowded("a"), "nothing ahead of it"
    state.inflight = {1: {"app": "a"}}
    assert state.crowded("a"), "0.9 + one more at 0.1"
    state.inflight = {1: {"app": "b"}}
    assert not state.crowded("a")
    t = [0.0]

    def tick(_):
        t[0] += 100
    state.inflight = {1: {"app": "a"}}
    state.wait_uncrowded("a", clock=lambda: t[0], sleep=tick)
    assert t[0] >= broker.CROWD_WAIT_S, "a stuck call holds it for a bounded time"


def test_g4_a_change_of_consent_is_one_step_across_processes(tmp_path):
    from server import consent
    out = consent.save({"models": False}, path=tmp_path / "consent.toml", who="t")
    assert out["models"] is False and (tmp_path / "consent.lock").exists()


def test_g4_a_papers_index_is_written_whole(tmp_path):
    from corpus.fetch import write_index
    write_index(tmp_path / "p.json", {"a": 1})
    assert (tmp_path / "p.json").read_text() == '{"a": 1}' and [p.name for p in tmp_path.iterdir()] == ["p.json"]


async def test_b1_two_nodes_extending_the_toolkit_at_once_lose_nothing(monkeypatch):
    """Read, a long planner call, assign: the last writer won, and a node closed on the lost entries failed at assembly."""
    from agents import toolkit
    bus = PageBus([])
    held = {"a": asyncio.Event(), "b": asyncio.Event()}
    entry = lambda n: {"name": n, "kind": "theorem", "lean": f"theorem {n} : True := trivial"}

    async def write(llm, kernel, statement, steps, *, have=None, attempt=None, **k):
        who = attempt["who"]
        await held[who].wait()
        return {"entries": [*(have or []), entry(who)], "file": who, "dropped": [], "cost": 0.1}

    async def check(kernel, entries, sections, defs, permitted):
        return entries, []
    monkeypatch.setattr(toolkit, "write", write)
    monkeypatch.setattr(toolkit, "check", check)
    monkeypatch.setattr(driver, "lean_tools", lambda *a, **k: [])
    tree = type("T", (), {"toolkit": {"entries": [entry("old")], "file": "old"}, "toolkit_lock": asyncio.Lock()})()
    have = tree.toolkit
    ctx = {**base_ctx(bus), "kernel": object()}
    st = {"id": "st", "theorem": "c"}

    def job(who):
        return asyncio.create_task(driver.make_toolkit(ctx, {"id": "c"}, st, [], [], have=have, attempt={"who": who}, t=tree, reply_id="r"))
    a, b = job("a"), job("b")
    await settle()
    held["a"].set()
    await a
    held["b"].set()
    await b
    assert [e["name"] for e in tree.toolkit["entries"]] == ["old", "a", "b"], "both additions stand, the old entries first"
    assert [e["replyId"] for e in bus.events] == ["r", "r"]


def restate_ctx(monkeypatch, nodes, *, skeleton=None):
    """A tree of `nodes` and its `restate`, the statement stated again given by the test, the Lean compared by a fake."""
    from agents import planner, tree
    bus = PageBus([{"id": "c", "ref": "c1", "kind": "claim"}])
    ctx = {**base_ctx(bus), "kernel": object(), "ledger": None, "budgets": {}}

    async def state_again(llm, messages, check, log=print):
        return {"lean": messages[1]["content"].split("NEW:")[1].split("\n")[0]}, ""
    monkeypatch.setattr(tree, "state_again", state_again)
    monkeypatch.setattr(driver, "lean_tools", lambda *a, **k: [])
    monkeypatch.setattr(driver, "lean_config", lambda: {"calls": 3})
    cbs = driver.tree_callbacks(ctx, {"id": "c", "ref": "c1"}, {"id": "st", "theorem": "c", "lean": pl.page_file([], "theorem c : True := by\n  sorry")}, None)

    class T:
        conditions = []

        def __init__(self):
            self.nodes = {n["node"]: n for n in nodes}
            self.skeleton = skeleton
            self.plan_lock = asyncio.Lock()
            self.toolkit = None

        async def put(self, node, **kw):
            node.update(kw)
    return cbs, T(), bus, planner


def step_node(n, lean):
    return {"node": n, "level": 1, "item": n, "theorem": f"c_{n}", "lean": lean, "state": "stated", "_text": "s"}


async def test_b8_two_sibling_restatements_are_checked_together(monkeypatch):
    """Each passed alone against the other's old Lean and failed only at assembly: the second sees the first's new Lean."""
    a, b = step_node("s1", "A"), step_node("s2", "B")
    cbs, t, bus, planner = restate_ctx(monkeypatch, [a, b], skeleton="exact foo")
    seen, gate = [], Gate()

    async def plan_file(kernel, statement, steps, conditions, skeleton):
        seen.append({s["claimId"]: s["lean"] for s in steps})
        await gate.hold()
        return {"file": "f", "uses": ["s1", "s2"]}
    monkeypatch.setattr(planner, "plan_file", plan_file)
    jobs = [asyncio.create_task(cbs["restate"](t, a, "x")), asyncio.create_task(cbs["restate"](t, b, "x"))]
    a["_text"], b["_text"] = "NEW:A2", "NEW:B2"
    await settle()
    assert gate.now == 1, "one restatement checks at a time"
    gate.release()
    assert await asyncio.gather(*jobs) == ["A2", "B2"]
    assert seen[1] == {"s1": "A2", "s2": "B2"}, "the second check saw the first's restatement"


async def test_a1_4_a_step_that_no_longer_fits_has_the_plans_proof_adapted_and_the_assembly_reads_the_new_proof(monkeypatch):
    a, b = step_node("s1", "A"), {**step_node("s2", "B"), "state": "closed"}
    a["_text"] = "NEW:A2"
    cbs, t, bus, planner = restate_ctx(monkeypatch, [a, b], skeleton="exact old")

    async def plan_file(kernel, statement, steps, conditions, skeleton):
        return {"file": "file2", "uses": ["s1", "s2"]} if skeleton == "exact new" else {"why": "type mismatch"}

    async def adapt(llm, st, old, stubs, changed, why, *, tools, lean_calls, log=print):
        assert old == "exact old" and changed == {"theorem": "c_s1", "old": "A", "new": "A2"} and why == "type mismatch"
        assert {s["lean"] for s in stubs} == {"A2", "B"}, "the closed sibling as it is"
        return "exact new"
    monkeypatch.setattr(planner, "plan_file", plan_file)
    monkeypatch.setattr(planner, "adapt", adapt)
    assert await cbs["restate"](t, a, "x") == "A2"
    assert t.skeleton == "exact new"
    ev = next(e for e in bus.events if e["type"] == "search")
    assert ev["status"] == "conditional" and ev["solution"] == "file2" and ev["skeleton"] == "exact new" and ev["assumes"] == ["s1", "s2"]


async def test_a1_4_an_adaptation_that_fails_refuses_the_restatement_as_before(monkeypatch):
    a = step_node("s1", "A")
    a["_text"] = "NEW:A2"
    cbs, t, bus, planner = restate_ctx(monkeypatch, [a], skeleton="exact old")

    async def plan_file(kernel, statement, steps, conditions, skeleton):
        return {"why": "type mismatch"}

    async def adapt(*p, **k):
        return "exact new"
    monkeypatch.setattr(planner, "plan_file", plan_file)
    monkeypatch.setattr(planner, "adapt", adapt)
    assert await cbs["restate"](t, a, "x") is None
    assert a["lean"] == "A" and "no longer fits" in a["_restate_failed"] and t.skeleton == "exact old"


async def test_a1_4_a_lemma_that_no_longer_fits_has_its_parents_proof_adapted(monkeypatch):
    up = {**step_node("s3", "S3"), "main": "OLD", "state": "planned", "lean": "S3"}
    a = {**step_node("rigid", "R"), "parentNode": "s3", "level": 2, "item": None, "_text": "NEW:R2"}
    cbs, t, bus, planner = restate_ctx(monkeypatch, [up, a])

    async def fits(kernel, parent, lemmas):
        return None if "NEWFILE" in parent["main"] else "Invalid field `imp`"

    async def adapt(*p, **k):
        return "exact new"
    monkeypatch.setattr(planner, "fits_parent", fits)
    monkeypatch.setattr(planner, "adapt", adapt)
    monkeypatch.setattr(planner, "skeleton_file", lambda st, proof: ("NEWFILE", "m"))
    assert await cbs["restate"](t, a, "x") == "R2"
    assert up["main"] == "NEWFILE" and up["_main"] == "NEWFILE"


class TickBus(PageBus):
    def __init__(self, claims, stmts=()):
        super().__init__(claims)
        self.events = Calls(stmts)


def small_tree(bus, nodes):
    from agents import tree
    t = tree.Tree({"bus": bus}, {"id": "c", "ref": "c1"}, {"id": "st", "theorem": "c", "lean": "L"}, reply=None, slots=asyncio.Semaphore(4),
                  attack=None, search=None, plan=None, restate=None, recheck=None, log=lambda *a: None)
    t.nodes = {n["node"]: n for n in nodes}
    return t


async def test_b4_a_node_saying_what_a_row_says_stops_when_the_row_is_proved():
    gate = Gate()
    n = {"node": "n", "level": 1, "theorem": "c_s1", "lean": "L", "state": "searching", "sameAs": "c2"}
    bus = TickBus([{"id": "c", "record": {}}, {"id": "c2", "ref": "c2", "marks": ["open"]}])
    t = small_tree(bus, [n])
    n["_task"] = asyncio.create_task(gate.hold())
    await settle()
    await driver.tree_tick(t, {"id": "c"})
    assert n["state"] == "searching" and gate.now == 1, "the row is not proved yet"
    bus.claims[1]["marks"] = ["proved"]
    await driver.tree_tick(t, {"id": "c"})
    assert n["state"] == "open" and n["_task"].cancelled() and "says the same" in n["why"]
    assert "c2" in t.at_rows


async def test_b5_a_step_adopted_during_a_tree_is_linked_to_the_node_at_work():
    n = {"node": "n", "level": 1, "theorem": "c_s1", "lean": "L", "state": "searching"}
    row = {"id": "c2", "ref": "c2", "signedStatementId": "st2", "marks": ["open"]}
    bus = TickBus([{"id": "c", "record": {"plan": {"conditions": [{"claimId": "c2", "item": "s2"}]}}}, row],
                  [{"type": "statement", "id": "st2", "theorem": "c_s2", "lean": "L2"}])
    t = small_tree(bus, [n])
    seen = []

    async def link(t_, node):
        seen.append([c["claimId"] for c in t_.conditions])
        return {"sameAs": "c2", "gives": "c2", "ref": "c2", "bridge": "b"}
    t.link = link
    await driver.tree_tick(t, {"id": "c"})
    assert seen == [["c2"]] and n["sameAs"] == "c2" and n["gives"] == "c2"
    await driver.tree_tick(t, {"id": "c"})
    assert len(seen) == 1, "compared once"


async def test_b7_one_negation_per_statement(monkeypatch):
    gate = Gate()

    async def once(ctx, claim, statement, *, turns):
        await gate.hold(claim["id"])
        return {"accepted": True, "by": claim["id"]}
    monkeypatch.setattr(driver, "refute_once", once)
    ctx = {"negations": {}}
    st = {"id": "st"}
    a, b = [asyncio.create_task(driver.refute(ctx, {"id": c}, st, turns=20)) for c in ("x", "y")]
    await settle()
    assert gate.entered == ["x"], "the second waits for the first"
    gate.release()
    assert await asyncio.gather(a, b) == [{"accepted": True, "by": "x"}] * 2
    await settle()
    assert ctx["negations"] == {}, "a later Prove may search again"


async def test_b7_the_negations_owner_stopped_stops_it_and_the_waiter_gets_nothing(monkeypatch):
    gate = Gate()

    async def once(ctx, claim, statement, *, turns):
        await gate.hold()
    monkeypatch.setattr(driver, "refute_once", once)
    ctx = {"negations": {}}
    a = asyncio.create_task(driver.refute(ctx, {"id": "x"}, {"id": "st"}, turns=20))
    await settle()
    b = asyncio.create_task(driver.refute(ctx, {"id": "y"}, {"id": "st"}, turns=20))
    await settle()
    a.cancel()
    assert await b is None


async def test_b3_closed_facts_are_pulled_by_name_and_go_with_the_proof(monkeypatch):
    """Nothing is paid unless it is used: a closed sibling's proof comes above a file that names it, and into its solution."""
    from agents import page_lean as pl, search
    sib = pl.page_file([], "theorem c_s1 : True := trivial")
    me = {"node": "n2", "level": 1, "theorem": "c_s2", "lean": pl.page_file([], "theorem c_s2 : True := by\n  sorry"), "state": "searching", "title": "b"}
    other = {"node": "n1", "level": 1, "theorem": "c_s1", "lean": sib, "state": "closed", "title": "a"}
    bus = PageBus([{"id": "c", "ref": "c1", "kind": "claim"}])
    from tests.test_hidden_subgoals import TreeKernel           # a node's facts are what Lean says it uses
    ctx = {**base_ctx(bus), "kernel": TreeKernel(), "ledger": None, "budgets": {}}
    monkeypatch.setattr(driver, "last_attempt", None, raising=False)
    cbs = driver.tree_callbacks(ctx, {"id": "c", "ref": "c1"}, {"id": "st", "theorem": "c", "lean": pl.page_file([], "theorem c : True := by\n  sorry")}, None)
    t = small_tree(bus, [me, other])
    t.solutions["n1"] = sib
    t.conditions = []
    got = {}

    async def fake_search(bus_, llm, kernel, ledger, claim, statement, **k):
        got.update(k)
        return {"status": "closed"}
    monkeypatch.setattr(search, "search", fake_search)
    monkeypatch.setattr(driver, "prover_briefing", lambda *a: {"tools": [], "calls": 3})
    await cbs["search"](t, me)
    assert await got["facts"](pl.page_file([], "theorem c_s2 : True := c_s3")) == [], "not named, nothing added"
    pulled = await got["facts"](pl.page_file([], "theorem c_s2 : True := c_s1"))
    assert [p["theorem"] for p in pulled] == ["c_s1"] and "trivial" in pulled[0]["lean"], "as a proof, not a stub"
    tool = got["briefing"]["tools"][-1]
    assert tool.name == "page.closed_facts" and "c_s1" in await tool.handler({})


async def test_a_step_of_a_new_plan_names_what_the_kernel_closed_under_the_plan_before(monkeypatch):
    """Prove on a new answer starts a tree that holds the new plan's steps only. What the kernel closed under the answer
    before is on the page: a step's prover is told how many there are, `page.closed_facts` lists them, a file that names
    one has its proof above it, and no step declares one's name again. A prover told "Nothing else is closed yet" with
    27 lemmas closed proves each of them a second time."""
    from agents import page_lean as pl, search
    old = pl.page_file([], "theorem c_s1 : True := trivial")
    me = {"node": "n2", "level": 1, "theorem": "c_s2", "lean": pl.page_file([], "theorem c_s2 : True := by\n  sorry"), "state": "searching", "title": "b"}
    bus = PageBus([{"id": "c", "ref": "c1", "kind": "claim"}])
    bus.events += [{"type": "subgoal", "claimId": "c", "node": "n1", "level": 1, "theorem": "c_s1", "title": "a", "replyId": "rp-old",
                    "lean": old, "state": "closed", "solution": old},
                   {"type": "subgoal", "claimId": "c", "node": "n0", "level": 1, "theorem": "c_s9", "title": "z", "replyId": "rp-old",
                    "lean": "L", "state": "open"}]
    from tests.test_hidden_subgoals import TreeKernel
    ctx = {**base_ctx(bus), "kernel": TreeKernel(), "ledger": None, "budgets": {}}
    monkeypatch.setattr(driver, "last_attempt", None, raising=False)
    cbs = driver.tree_callbacks(ctx, {"id": "c", "ref": "c1"}, {"id": "st", "theorem": "c", "lean": pl.page_file([], "theorem c : True := by\n  sorry")}, None)
    t = small_tree(bus, [me])
    t.conditions = []
    got = {}

    async def fake_search(bus_, llm, kernel, ledger, claim, statement, **k):
        got.update(k)
        return {"status": "closed"}
    monkeypatch.setattr(search, "search", fake_search)
    monkeypatch.setattr(driver, "prover_briefing", lambda *a: {"tools": [], "calls": 3})
    await cbs["search"](t, me)
    assert "The kernel closed 1 step and lemmas on this page under an earlier plan" in got["notes"]
    listed = await got["briefing"]["tools"][-1].handler({})
    assert "c_s1:" in listed and "c_s9" not in listed, "the closed one, never the open one"
    pulled = await got["facts"](pl.page_file([], "theorem c_s2 : True := c_s1"))
    assert [p["theorem"] for p in pulled] == ["c_s1"] and "trivial" in pulled[0]["lean"], "as a proof, not a stub"
    assert "c_s1" in got["taken"], "a name the prover may not declare again"


async def test_a_prover_file_that_does_not_compile_is_its_feedback_not_a_workspace_failure(monkeypatch):
    """A step with a failed `linarith` or a name not in Mathlib (`EuclideanSpace.norm_single`) is not a failure of the
    workspace, raised by the question of which facts the file uses. A file Lean reports
    no theorem of gets no fact above it, and the turn's own compile gives the prover its errors (one that compiles with
    errors is read leniently, `test_a_file_with_errors_is_read_for_what_elaborated`)."""
    from agents import page_lean as pl, search
    sib = pl.page_file([], "theorem c_s1 : True := trivial")
    me = {"node": "n2", "level": 1, "theorem": "c_s2", "lean": pl.page_file([], "theorem c_s2 : True := by\n  sorry"), "state": "searching", "title": "b"}
    other = {"node": "n1", "level": 1, "theorem": "c_s1", "lean": sib, "state": "closed", "title": "a"}
    bus = PageBus([{"id": "c", "ref": "c1", "kind": "claim"}])
    from tests.test_hidden_subgoals import TreeKernel

    class Erring(TreeKernel):
        async def compile(self, source, names=None, timeout_s=None, **kw):
            if "norm_single" in source:
                return {"messages": [{"severity": "error", "line": 3, "text": "Unknown constant `EuclideanSpace.norm_single`"}], "axioms": {}}
            return await super().compile(source, names, timeout_s=timeout_s, **kw)
    ctx = {**base_ctx(bus), "kernel": Erring(), "ledger": None, "budgets": {}}
    monkeypatch.setattr(driver, "last_attempt", None, raising=False)
    cbs = driver.tree_callbacks(ctx, {"id": "c", "ref": "c1"}, {"id": "st", "theorem": "c", "lean": pl.page_file([], "theorem c : True := by\n  sorry")}, None)
    t = small_tree(bus, [me, other])
    t.solutions["n1"] = sib
    t.conditions = []
    got = {}

    async def fake_search(bus_, llm, kernel, ledger, claim, statement, **k):
        got.update(k)
        return {"status": "closed"}
    monkeypatch.setattr(search, "search", fake_search)
    monkeypatch.setattr(driver, "prover_briefing", lambda *a: {"tools": [], "calls": 3})
    await cbs["search"](t, me)
    pulled = await got["facts"](pl.page_file([], "theorem c_s2 : True := by\n  exact EuclideanSpace.norm_single"))
    assert pulled == [], "nothing above a file Lean cannot read: the compile that follows says what is wrong"


def test_a_file_with_errors_is_read_for_what_elaborated():
    """The uses of a prover's file with its own errors, from what elaborated, when Lean reports the theorem."""
    from agents import lean_uses
    compiled = {"messages": [{"severity": "error", "text": "linarith failed"}],
                "inspect": {"c_s2": {"uses": ["c_s1"]}, "c_s1": {"uses": []}}}
    facts = [{"theorem": "c_s1"}, {"theorem": "c_s3"}]
    assert lean_uses.of(compiled, "c_s2", facts, lenient=True) == [{"theorem": "c_s1"}]
    import pytest
    with pytest.raises(lean_uses.LeanUnread):
        lean_uses.of(compiled, "c_s2", facts)
    with pytest.raises(lean_uses.LeanUnread):
        lean_uses.of({**compiled, "inspect": {}}, "c_s2", facts, lenient=True)


ROW_S = {"type": "claim", "id": "c-s", "author": "author1", "strokeIds": ["s-2"], "short": "s", "kind": "claim", "prose": "Another claim."}


def cancels_of(bus, cid):
    return [e for e in bus.log if e.get("type") == "cancel" and e.get("claimId") == cid]


async def test_27_a_rows_stop_undoes_every_job_of_that_row_and_no_other(monkeypatch):
    """Bring up to date runs Re-formalize and Ideas on a row at once, so the row's one stop cannot be "stop ideas".
    The row's Stop is a `halt` naming the row: each of its lanes undone, other rows untouched."""
    from test_chair_task import until
    gate = Gate()
    ended = []

    async def held(claim, lane):
        try:
            await gate.hold((claim["id"], lane))
        except asyncio.CancelledError:
            ended.append((claim["id"], lane))
            raise
        return "answered"

    async def genius(ctx, claim, *, verb, request_id=None):
        if claim["id"] not in ("c-r", "c-s"):          # the bus's own question, answered unasked
            return "answered"
        return await held(claim, "genius")

    async def experiment(ctx, claim, *, verb, request_id=None):
        return await held(claim, "experimenter")

    async def then(bus, ctx):
        bus._put(request("rq-1", "ideas"))
        bus._put(request("rq-2", "test examples"))
        bus._put({**request("rq-3", "ideas"), "claimId": "c-s"})
        await until(lambda: len(gate.entered) == 3, "three jobs on two rows")
        bus._put({"type": "halt", "id": "ha-row", "author": "author1", "claimId": "c-r", "reason": "the row's Stop"})
        await until(lambda: len(cancels_of(bus, "c-r")) == 2, "both lanes of c-r undone")
        assert sorted(ended) == [("c-r", "experimenter"), ("c-r", "genius")]
        assert not cancels_of(bus, "c-s"), "another row works on"
        assert {r for e in cancels_of(bus, "c-r") for r in e["requestIds"]} == {"rq-1", "rq-2"}
        gate.release()
    await in_loop(monkeypatch, then, rows=[ROW, ROW_S], work_genius=genius, work_experiment=experiment)


QUESTION = {"type": "claim", "id": "c-r", "author": "author1", "strokeIds": ["s-1"], "short": "q", "kind": "question", "prose": "Why?"}


async def test_27_a_cancel_of_a_tap_waiting_behind_a_job_no_tap_started_leaves_that_job(monkeypatch):
    """A tap behind a job no tap started waits; its 🛑 names it: taken out of the queue, the job goes on, and the tap
    never runs. The 🛑 is not a second tap that queues the verb again."""
    from test_chair_task import until
    gate = Gate()
    ran = []

    async def genius(ctx, claim, *, verb, request_id=None):
        if claim["id"] != "c-r":                        # the bus's own question, answered unasked
            return "answered"
        ran.append((verb, request_id))
        if verb == "answer":
            await gate.hold()
        return "answered"

    async def then(bus, ctx):
        await until(lambda: ran == [("answer", None)], "the question's own answer, no tap")
        bus._put(request("rq-1", "ideas"))
        await asyncio.sleep(0.15)
        bus._put(request("rq-2", "ideas", stop=True, cancels="rq-1"))
        await until(lambda: cancels_of(bus, "c-r"), "the waiting tap withdrawn")
        assert cancels_of(bus, "c-r")[0]["requestIds"] == ["rq-1", "rq-2"] and not gate.go.is_set()
        gate.release()
        await asyncio.sleep(0.2)
        assert ran == [("answer", None)], "the cancelled tap never ran"
    await in_loop(monkeypatch, then, rows=[QUESTION], work_genius=genius)


async def test_27_a_cancel_of_the_running_tap_undoes_it_as_a_second_tap(monkeypatch):
    from test_chair_task import until
    gate = Gate()
    ended = []

    async def genius(ctx, claim, *, verb, request_id=None):
        try:
            await gate.hold()
        except asyncio.CancelledError:
            ended.append(request_id)
            raise
        return "answered"

    async def then(bus, ctx):
        bus._put(request("rq-1", "ideas"))
        await until(lambda: gate.entered, "the tap's job")
        bus._put(request("rq-2", "ideas", stop=True, cancels="rq-1"))
        await until(lambda: ended == ["rq-1"], "undone")
        await until(lambda: cancels_of(bus, "c-r"), "its cancel")
        assert set(cancels_of(bus, "c-r")[0]["requestIds"]) >= {"rq-1"}
    await in_loop(monkeypatch, then, rows=[ROW], work_genius=genius)


ASSUMPTION = {"type": "claim", "id": "c-r", "author": "author1", "strokeIds": ["s-1"], "short": "a", "kind": "assumption",
              "prose": "Suppose r is positive.", "buttons": ["formalise"]}


async def test_27_a_tap_the_agents_do_not_work_on_the_row_is_withdrawn_at_once(monkeypatch):
    """Ideas on an assumption is not only logged ("not in this cut") with its button read as a cancel; the driver answers
    it with a cancel, and nothing runs."""
    from test_chair_task import until
    ran = []

    async def genius(ctx, claim, *, verb, request_id=None):
        if claim["id"] == "c-r":
            ran.append(verb)
        return "answered"

    async def then(bus, ctx):
        bus._put(request("rq-1", "ideas"))
        await until(lambda: cancels_of(bus, "c-r"), "the tap withdrawn")
        assert cancels_of(bus, "c-r")[0]["requestIds"] == ["rq-1"] and cancels_of(bus, "c-r")[0]["lane"] == "genius"
        await asyncio.sleep(0.2)
        assert ran == []
    await in_loop(monkeypatch, then, rows=[ASSUMPTION], work_genius=genius)


async def test_a_step_stated_again_on_the_planner_s_word_is_not_told_of_a_counterexample(monkeypatch):
    """The tree states a step again after a confirmed counterexample and after the planner's word that it cannot be
    proved as stated; only the first was checked by a program, and the call says which it is."""
    from agents import tree
    from agents.prompts import TREE_ADAPT, TREE_RESTATE
    told = []

    async def state_again(llm, messages, check, log=print):
        told.append(messages[1]["content"])
        return None, "not stated"
    for planner_word in (False, True):
        a = step_node("s1", "A")
        cbs, t, bus, _ = restate_ctx(monkeypatch, [a])
        monkeypatch.setattr(tree, "state_again", state_again)
        await cbs["restate"](t, a, "p = 0 breaks it", planner=planner_word)
    assert "The counterexample, confirmed by a second program: p = 0 breaks it" in told[0] and "planner" not in told[0]
    assert "The planner could not plan a proof of it and says why: p = 0 breaks it. No program checked this." in told[1]
    assert "counterexample" not in told[1].split("```")[-1].split("Against")[0]
    for prompt in (TREE_RESTATE, TREE_ADAPT):
        assert "a counterexample checked by a second program, or the planner's finding that it cannot be proved as stated" in prompt.replace("\\\n", "").replace("\n", " ")


async def test_a_step_a_deciding_tactic_closes_as_stated_is_closed_at_stating_never_attacked_or_searched():
    n = {"node": "n", "level": 1, "theorem": "c_s1", "lean": "L", "state": "stated"}
    t = small_tree(TickBus([{"id": "c", "record": {}}]), [n])

    async def compare(t_, node):
        return {"solution": "FILE := by\n  decide\n", "decided": "decide"}
    t.compare = compare
    assert await t.same_as(n) == "closed"
    assert n["state"] == "closed" and t.solutions["n"] == "FILE := by\n  decide\n" and "decided as stated by `decide`" in n["why"]
    assert not n.get("sameRef")
