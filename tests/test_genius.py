"""The Genius's loop against a scripted model, a scripted Critic and the fake sandbox (fast)."""

import json

from aiohttp.test_utils import TestServer

from agents import genius
from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.schemas import fix_latex_escapes, parse_genius, parse_verdict
from sandbox.client import SandboxClient
from server.marks import mark_of
from server.store import validate
from tests.fake_agents import fake_sandbox_app, program

CLAIM = {"id": "cq", "short": "concentrated", "kind": "question", "prose": "Is $|B_\\theta|$ concentrated near $n/3$?", "symbols": {}}
DEFN = {"id": "cd", "short": "b-theta", "kind": "definition", "prose": "$B_\\theta = \\{a \\in A : \\{a\\theta\\} \\in (1/3, 2/3)\\}$", "marks": ["open"]}


def final(**kw) -> str:
    base = {"restated": "Is |B_θ| close to n/3 for most θ?", "outcome": "answered", "short": "Yes: the variance is O(n (log log n)^2).",
            "steps": [{"label": "derived", "text": "Var |B_θ| is a sum of covariances.", "hypotheses": ["A finite"]},
                      {"label": "derived", "text": "Each covariance EQUALS gcd(a,b)^2/(3ab).", "hypotheses": []},
                      {"label": "remembered", "text": "Gál: the GCD sum is at most C n (log log n)^2.", "hypotheses": [], "source": "Gál 1949"}],
            "further": [{"kind": "question", "text": "For which A is the variance that large?"}],
            "testable": {"statement": "Var|B_θ| ≤ n for random A", "domain": "random A ⊆ {1,…,100}"}}
    return json.dumps({**base, **kw})


class Bus:
    page = "1"

    def __init__(self):
        self.events = []

    async def state(self):
        return {"claims": [CLAIM, DEFN]}

    async def state_of(self, page):
        return {"claims": [CLAIM, DEFN]} if page == "1" else {"claims": []}

    async def pages(self):
        return ["1"]

    async def append(self, ev):
        ev = {"board": "t", "page": "1", "t0": 1, "seq": len(self.events) + 1, **ev}
        assert validate(ev) is None, validate(ev)
        self.events.append(ev)
        return ev

    def of(self, t):
        return [e for e in self.events if e["type"] == t]


async def tools():
    srv = TestServer(fake_sandbox_app())
    await srv.start_server()
    ledger = Ledger()
    exp = FakeLLM([{"tag": "experimenter", "match": "", "reply": program({"status": "no counterexample", "bound": "10^4 random sets", "checked": 10000})}], ledger)
    lib = FakeLLM([{"tag": "librarian", "match": "", "reply": json.dumps({"paragraph": None})}], ledger)
    return srv, {"online": None, "sandbox": SandboxClient(f"http://127.0.0.1:{srv.port}"), "experimenter_llm": exp, "librarian_llm": lib,
                 "experiment_kw": {"turns": 1, "wall_s": 5}}, ledger


async def test_two_rounds_the_objection_met_is_resolved_and_the_open_one_stays_on_the_reply():
    srv, tl, ledger = await tools()
    try:
        bus, notes = Bus(), []

        async def progress(agent, text, done=False):
            notes.append(f"{agent}: {text}")
        g = FakeLLM([{"tag": "genius", "match": "", "reply": final()},
                     {"tag": "genius.revise", "match": "", "reply": final(steps=json.loads(final())["steps"][:1] + [
                         {"label": "derived", "text": "Each covariance is AT MOST gcd(a,b)^2/(3ab) in absolute value.", "hypotheses": []},
                         json.loads(final())["steps"][2]], responses=[{"objection": "o1-1", "action": "fixed", "text": "now a bound"}])}], ledger)
        v = FakeLLM([{"tag": "verifier.refute", "match": "", "reply": json.dumps({"restated_faithfully": True, "testable": True, "experiment": "sample Var|B_θ|/n", "suspect": []})},
                     {"tag": "verifier.steps", "match": "", "once": True, "reply": json.dumps({"verdict": "objections", "objections": [
                         {"step": 2, "severity": "fatal", "text": "Step 2 claims equality; only an upper bound holds."},
                         {"step": 3, "severity": "gap", "text": "Step 3 is a recollection I cannot vouch for."}], "resolved": []})},
                     {"tag": "verifier.steps", "match": "", "reply": json.dumps({"verdict": "objections", "objections": [], "resolved": ["o1-1"]})}], ledger)
        reply = await genius.answer(bus, g, v, tl, CLAIM, [CLAIM, DEFN], budget={"rounds": 3}, progress=progress)
        assert reply["outcome"] == "answered" and reply["rounds"] == 2 and "AT MOST" in reply["steps"][1]["text"]
        assert [(o["id"], o["status"]) for o in reply["objections"]] == [("o1-1", "resolved"), ("o1-2", "open")]
        assert reply["criticModel"] == "fake" and reply["spent"]["tokens"] > 0 and "marks" not in json.dumps(reply)
        ev = bus.of("evidence")[0]
        assert ev["replyId"] == reply["id"] and ev["purpose"] == "refute" and ev["status"] == "no counterexample"
        # the verifier saw the written answer and the test, never the generator's messages
        assert all(c["tag"].startswith("verifier") for c in v.calls) and len(v.calls) == 3
        assert any(n.startswith("Critic: trying to refute") for n in notes) and any("revising" in n for n in notes)
        assert any(n.startswith("Librarian: looking up what the answer remembers · 1 result") for n in notes)      # before the Critic read it
        assert notes.index(next(n for n in notes if n.startswith("Librarian: looking up"))) < notes.index(next(n for n in notes if "step by step" in n))
        assert not bus.of("citation")                                              # looked for (the fixture's Librarian finds nothing), not found
        # and the page: open, with the provenance the fold computes
        by = {}
        for e in bus.events:
            by.setdefault(e["type"], []).append(e)
        m = mark_of(CLAIM, by)
        assert m.marks == ["open"] and m.small_print.startswith("Genius · 2 rounds · Critic: 1 objection open · 2 derived, 1 remembered, 0 assumed · no counterexample")
    finally:
        await srv.close()


async def test_a_silent_model_and_an_unreadable_critic_end_in_a_reply():
    srv, tl, ledger = await tools()
    try:
        bus = Bus()
        v = FakeLLM([{"tag": "verifier.refute", "match": "", "reply": "{}"}, {"tag": "verifier.steps", "match": "", "reply": "I think it is fine."}], ledger)
        r = await genius.answer(bus, FakeLLM([{"tag": "genius", "match": "", "reply": final(testable=None)}], ledger), v, tl, CLAIM, [CLAIM])
        assert r["rounds"] == 0 and "not verified" in r["note"]                  # never shown as passed
        r = await genius.answer(bus, FakeLLM([], ledger, fallback="no json here"), v, tl, CLAIM, [CLAIM])
        assert r["outcome"] == "unanswered" and "could not be read" in r["note"] and r["steps"] == []
        assert len(bus.of("reply")) == 2                                          # no ceiling of the Genius's own
    finally:
        await srv.close()


async def test_tools_are_counted_and_ideas_mode_carries_the_request():
    srv, tl, ledger = await tools()
    try:
        bus = Bus()
        call = json.dumps({"tool": "librarian.lookup", "args": {"query": "GCD sums"}})     # offline here: it says so and reads the local index
        g = FakeLLM([{"tag": "genius.ideas", "match": "No calls of that tool's kind are left", "reply": final(outcome="answered", short="Try the variance.")},
                     {"tag": "genius.ideas", "match": "", "reply": call}], ledger)
        v = FakeLLM([{"tag": "verifier.steps", "match": "", "reply": json.dumps({"verdict": "pass", "objections": [], "resolved": []})}], ledger)
        r = await genius.answer(bus, g, v, tl, DEFN, [CLAIM, DEFN], mode="ideas", request_id="rq9", budget={"tool_calls": 2})
        assert r["mode"] == "ideas" and r["requestId"] == "rq9" and len(r["tools"]) == 2 and r["rounds"] == 1
        assert not bus.of("evidence")                                           # ideas are read once, not tested
    finally:
        await srv.close()


def test_every_step_is_one_kind_of_row():
    """A step is a claim, a definition or an example, as the Genius says and as the Conjecturer's rules settle it;
    a definition is "defined" or "remembered", never "derived"; a step is never a question; a reply without kinds is all claims."""
    def kinds(*steps, further=()):
        d = parse_genius(final(steps=list(steps), further=list(further)))
        return [(s["kind"], s["label"]) for s in d["steps"]], [f["kind"] for f in d["further"]]
    assert kinds({"label": "derived", "text": "Var is a sum."})[0] == [("claim", "derived")]
    assert kinds({"kind": "definition", "label": "derived", "text": "Let $D = \\sum_a f(a\\theta)$."})[0] == [("definition", "defined")]
    assert kinds({"kind": "definition", "label": "remembered", "text": "A Sidon set has distinct pairwise sums.", "source": "Sidon"})[0] == [("definition", "remembered")]
    assert kinds({"label": "defined", "text": "Call $A$ tame if it is sum-free."})[0] == [("definition", "defined")]
    # a setup that asserts nothing is a definition whatever the model said; a setup with a conclusion stays a claim
    assert kinds({"kind": "claim", "label": "derived", "text": "Let $f(n) = n^2 + 1$."})[0] == [("definition", "defined")]
    assert kinds({"kind": "claim", "label": "derived", "text": "Let $f(n) = n^2 + 1$. Then $f$ is injective."})[0] == [("claim", "derived")]
    assert kinds({"kind": "example", "label": "derived", "text": "For example, $f(2) = 5$."})[0] == [("example", "derived")]
    assert kinds({"kind": "example", "label": "derived", "text": "$f(2) = 5$ and $f(3) = 10$."})[0] == [("claim", "derived")]
    # never a question as a step; "defined" on what the rules make a claim says nothing was argued
    assert kinds({"kind": "question", "label": "derived", "text": "Find all $n$ with $f(n)$ prime."})[0] == [("claim", "derived")]
    assert kinds({"kind": "definition", "label": "defined", "text": "Prove that $f$ is injective."})[0] == [("claim", "assumed")]
    assert kinds(further=[{"kind": "definition", "text": "Call $A$ tame if ..."}, {"kind": "example", "text": "For example $A = \\{1\\}$."},
                          {"kind": "theorem", "text": "Is it sharp?"}, {"kind": "claim", "text": "Find the constant."}])[1] == \
        ["definition", "example", "question", "question"]


def test_parsers_keep_latex_and_refuse_what_is_not_an_answer():
    raw = '{"restated": "Is $|B_\\theta| \\ge n/3$?\\nYes", "outcome": "answered", "short": "$\\frac{1}{3}$", "steps": [{"label": "derived", "text": "$\\nu \\le \\tau$"}]}'
    d = parse_genius(raw)
    assert d["restated"] == "Is $|B_\\theta| \\ge n/3$?\nYes" and d["short"] == "$\\frac{1}{3}$" and d["steps"][0]["text"] == "$\\nu \\le \\tau$"
    assert fix_latex_escapes('"a\\nb"') == '"a\\nb"'
    for bad in ('{"outcome": "proved", "restated": "x", "short": "y"}', '{"tool": "shell", "args": {"query": "rm"}}',
                '{"outcome": "answered", "restated": "x", "short": "y", "steps": [{"label": "certain", "text": "z"}]}', "prose"):
        try:
            parse_genius(bad)
            raise AssertionError(bad)
        except ValueError:
            pass
    assert parse_verdict("looks fine to me") is None and parse_verdict('{"verdict": "pass", "objections": [{"text": "gap in step 2"}]}')["verdict"] == "objections"


# ---- two stages: a quick answer from memory with one quick reading, then "Try harder" ----

QUICK = json.dumps({"known": True, "restated": "Is the arc (1/3, 2/3) of the circle sum-free?", "outcome": "answered", "short": "Yes: x + y lies in (2/3, 4/3).",
                    "steps": [{"label": "derived", "text": "For x, y in (1/3, 2/3), x + y is in (2/3, 4/3), which misses (1/3, 2/3) mod 1.", "hypotheses": []},
                              {"label": "remembered", "text": "This is the arc in Erdős's argument.", "hypotheses": [], "source": "Erdős 1965"}], "further": []})
AGREE = {"tag": "verifier.quick", "match": "", "reply": json.dumps({"verdict": "agree", "why": "the sum of two points of the arc leaves it"})}


async def test_a_question_the_genius_knows_is_answered_at_once_and_says_so():
    srv, tl, ledger = await tools()
    try:
        bus = Bus()
        g = FakeLLM([{"tag": "genius.quick", "match": "", "reply": QUICK}], ledger)
        v = FakeLLM([AGREE], ledger)
        r = await genius.answer(bus, g, v, tl, CLAIM, [CLAIM])
        assert r["stage"] == "quick" and r["outcome"] == "answered" and r["rounds"] == 0 and r["critic"]["verdict"] == "agree"
        assert [c["tag"] for c in g.calls] == ["genius.quick"] and [c["tag"] for c in v.calls] == ["verifier.quick"]
        assert g.calls[0]["reasoning"] == {"enabled": False} and v.calls[0]["reasoning"] == {"enabled": False}      # no thinking in stage one
        assert not bus.of("evidence") and not bus.of("lookup")                   # no program, nothing asked outside
        by = {}
        for e in bus.events:
            by.setdefault(e["type"], []).append(e)
        sp = mark_of(CLAIM, by).small_print
        assert sp.startswith("Genius · quick answer, without reasoning · Critic agrees on one quick reading · try harder") and "round" not in sp
        assert "1 derived, 1 remembered, 0 assumed" in sp and mark_of(CLAIM, by).marks == ["open"]
    finally:
        await srv.close()


async def test_a_quick_answers_book_is_looked_up_in_the_mirror_and_nothing_leaves(monkeypatch):
    """A book the quick answer names is looked up in the zbMATH mirror, not shown "not found in the local index"."""
    from agents import librarian
    from tests.test_reference import DOCARMO, DOCARMO_ZB, mirror_of
    monkeypatch.setattr(librarian.services, "zbmath", mirror_of([DOCARMO_ZB], []))
    quick = json.loads(QUICK)
    quick["steps"][1] = {"label": "remembered", "text": "The catenoid is the minimal surface of revolution.", "hypotheses": [],
                         "source": "do Carmo, Differential Geometry of Curves and Surfaces", "ref": DOCARMO}
    srv, tl, ledger = await tools()
    try:
        bus = Bus()
        g = FakeLLM([{"tag": "genius.quick", "match": "", "reply": json.dumps(quick)}], ledger)
        r = await genius.answer(bus, g, FakeLLM([AGREE], ledger), tl, CLAIM, [CLAIM])
        assert r["stage"] == "quick" and r["steps"][1]["ref"]["title"] == DOCARMO["title"]
        [ref] = bus.of("reference")
        assert ref["replyId"] == r["id"] and ref["step"] == 2 and ref["exists"] and ref["record"]["id"] == "Zbl 0326.53001"
        assert not bus.of("lookup") and [c["tag"] for c in g.calls] == ["genius.quick"]       # nothing outside, no other call
    finally:
        await srv.close()


async def test_not_known_unsure_and_try_harder_all_lead_to_the_thorough_stage():
    srv, tl, ledger = await tools()
    try:
        full = {"tag": "genius", "match": "", "reply": final(testable=None)}
        passed = {"tag": "verifier.steps", "match": "", "reply": json.dumps({"verdict": "pass", "objections": [], "resolved": []})}
        plan = {"tag": "verifier.refute", "match": "", "reply": "{}"}
        # the Genius says it does not know at once: no quick reading, straight on
        bus = Bus()
        g = FakeLLM([{"tag": "genius.quick", "match": "", "reply": json.dumps({"known": False, "why": "needs a variance computation"})}, full], ledger)
        v = FakeLLM([AGREE, plan, passed], ledger)
        r = await genius.answer(bus, g, v, tl, CLAIM, [CLAIM])
        assert r["stage"] == "full" and r["rounds"] == 1 and "verifier.quick" not in [c["tag"] for c in v.calls]
        # the Critic is unsure: the quick answer is not shown, and the thorough stage is told what it was
        bus = Bus()
        g = FakeLLM([{"tag": "genius.quick", "match": "", "reply": QUICK}, {"tag": "genius", "match": "quick verdict on it was “unsure”", "reply": final(testable=None)}], ledger)
        v = FakeLLM([{"tag": "verifier.quick", "match": "", "reply": json.dumps({"verdict": "unsure", "why": "I would have to check the wrap-around"})}, plan, passed], ledger)
        r = await genius.answer(bus, g, v, tl, CLAIM, [CLAIM])
        assert r["stage"] == "full" and len(bus.of("reply")) == 1 and [c["tag"] for c in g.calls] == ["genius.quick", "genius"]
        # "Try harder": no quick stage at all, and the earlier quick answer travels as a hint
        bus = Bus()
        g = FakeLLM([{"tag": "genius.quick", "match": "", "reply": QUICK}, {"tag": "genius", "match": "asked you to try harder", "reply": final(testable=None)}], ledger)
        r = await genius.answer(bus, g, FakeLLM([AGREE, plan, passed], ledger), tl, CLAIM, [CLAIM], thorough=True, request_id="rq-h",
                                prior="A quick answer from memory was shown to the mathematician, who asked you to try harder: “Yes.”")
        assert r["stage"] == "full" and r["requestId"] == "rq-h" and [c["tag"] for c in g.calls] == ["genius"]
        # a guess dressed as knowledge (five steps, or an "unanswered") is not a quick answer
        from agents.schemas import parse_quick
        long = json.loads(QUICK); long["steps"] = long["steps"] * 3
        assert parse_quick(json.dumps(long)) is None and parse_quick(json.dumps({**json.loads(QUICK), "outcome": "unanswered"})) is None
        assert parse_quick("{}") is None and parse_quick(QUICK)["short"].startswith("Yes")
    finally:
        await srv.close()


def test_an_answer_that_thinks_aloud_was_not_known_at_once():
    """"No. It is not sum-free … Let me be exact … Actually (1/3, 2/3) IS sum-free" is no answer known at once, even
    when the Critic agrees."""
    from agents.schemas import parse_quick
    base = json.loads(QUICK)
    assert parse_quick(json.dumps(base)) is not None
    for short in ("No. It is not sum-free: 0.4 + 0.4 = 0.8. Let me be exact: 0.8 is outside. Actually the arc IS sum-free.",
                  "Yes, I think so.", "Is it? Probably yes.", "Yes. " + "x" * 400, "Wait, no: take x = y = 0.4."):
        assert parse_quick(json.dumps({**base, "short": short})) is None, short
    wobbly = {**base, "steps": [{"label": "derived", "text": "The sum is in (2/3, 4/3). Hmm, mod 1 that is fine.", "hypotheses": []}]}
    assert parse_quick(json.dumps(wobbly)) is None


async def test_a_remembered_result_is_confirmed_before_the_critic_reads_and_cited_under_its_final_step_number(tmp_path, monkeypatch):
    """The first round asks the Librarian whether what the answer names exists. The Critic is shown the
    statement found and reads the step against it; a revision renumbers the steps, and the citation carries the final number."""
    from corpus import index, names
    from tests.test_names import DATA
    src = tmp_path / "pw.json"
    src.write_text(json.dumps(DATA))
    names.build(src, None, tmp_path / "names.sqlite", log=lambda *_: None)
    monkeypatch.setattr(names, "DB", tmp_path / "names.sqlite")
    monkeypatch.setattr(index, "INDEX", tmp_path / "papers")
    srv, tl, ledger = await tools()
    try:
        bus = Bus()
        steps = json.loads(final())["steps"]
        steps[2] = {**steps[2], "source": "Gál's theorem on GCD sums"}
        g = FakeLLM([{"tag": "genius", "match": "", "reply": final(steps=steps)},
                     {"tag": "genius.revise", "match": "", "reply": final(steps=[steps[0], steps[2]])}], ledger)         # step 2 dropped: the recollection is now step 2
        found = json.dumps({"verdict": "objections", "objections": [{"step": 2, "severity": "fatal", "text": "Equality is claimed; only a bound holds."}], "resolved": []})
        blind = json.dumps({"verdict": "objections", "objections": [{"step": 3, "severity": "gap", "text": "I cannot vouch for this recollection."}], "resolved": []})
        v = FakeLLM([{"tag": "verifier.refute", "match": "", "reply": json.dumps({"restated_faithfully": True, "testable": False, "experiment": None, "suspect": []})},
                     {"tag": "verifier.sense", "match": "", "reply": json.dumps({"sense": "states", "why": "the same bound"})},
                     {"tag": "verifier.steps", "match": "the Librarian found it, verbatim, in ProofWiki · Gál's Theorem on GCD Sums", "once": True, "reply": found},
                     {"tag": "verifier.steps", "match": "the Librarian found it, verbatim", "reply": json.dumps({"verdict": "pass", "objections": [], "resolved": ["o1-1"]})},
                     {"tag": "verifier.steps", "match": "", "reply": blind}], ledger)
        tl["verifier_llm"] = v
        reply = await genius.answer(bus, g, v, tl, CLAIM, [CLAIM, DEFN], budget={"rounds": 3})
        assert reply["rounds"] == 2 and len(reply["steps"]) == 2 and [o["status"] for o in reply["objections"]] == ["resolved"]      # no "cannot vouch" gap
        cites = bus.of("citation")
        assert len(cites) == 1 and cites[0]["replyId"] == reply["id"] and cites[0]["step"] == 2 and cites[0]["paperId"] == "pw:7"
        assert cites[0]["verified"] and cites[0]["sourceKind"] == "reference" and "_text" not in cites[0] and "requestId" not in cites[0]
        assert [e["type"] for e in bus.events].index("reply") < [e["type"] for e in bus.events].index("citation")
        assert not tl["librarian_llm"].calls                       # filed under the very name the step gave: no model pointed at anything
    finally:
        await srv.close()


async def test_a_remembered_reference_is_checked_part_by_part_before_the_critic_reads_and_recorded_under_its_step(tmp_path, monkeypatch):
    """R-150: the step's `ref` is looked for in the zbMATH mirror; the Critic is told the publication exists, which
    part differs, and that its words were not seen; the `reference` event carries the final step number."""
    from agents import librarian
    from corpus import index, names
    from tests.test_reference import ZHANG, ZHANG_ZB, mirror_of
    monkeypatch.setattr(names, "available", lambda: False)
    monkeypatch.setattr(index, "INDEX", tmp_path / "papers")
    monkeypatch.setattr(librarian.services, "zbmath", mirror_of([ZHANG_ZB], []))
    srv, tl, ledger = await tools()
    try:
        bus = Bus()
        steps = json.loads(final())["steps"]
        steps[2] = {**steps[2], "source": "Zhang, Ann. of Math. 2013", "ref": {**ZHANG, "year": 2013}}
        g = FakeLLM([{"tag": "genius", "match": "", "reply": final(steps=steps)}], ledger)
        v = FakeLLM([{"tag": "verifier.refute", "match": "", "reply": json.dumps({"restated_faithfully": True, "testable": False, "experiment": None, "suspect": []})},
                     {"tag": "verifier.steps", "match": "year: remembered 2013, the record 2014", "reply": json.dumps({"verdict": "pass", "objections": [], "resolved": []})},
                     {"tag": "verifier.steps", "match": "", "reply": json.dumps({"verdict": "objections", "objections": [{"step": 3, "severity": "gap", "text": "not told"}], "resolved": []})}], ledger)
        tl["verifier_llm"] = v
        reply = await genius.answer(bus, g, v, tl, CLAIM, [CLAIM, DEFN], budget={"rounds": 1})
        assert reply["objections"] == []                       # the Critic was told what the record says
        refs = bus.of("reference")
        assert len(refs) == 1 and refs[0]["step"] == 3 and refs[0]["replyId"] == reply["id"] and refs[0]["record"]["id"] == "Zbl 1290.11128"
        assert validate(refs[0]) is None and not bus.of("lookup")          # the mirror is no lookup
    finally:
        await srv.close()


async def test_a_page_pull_costs_no_tool_call_and_is_on_the_record_of_the_reply():
    srv, tl, ledger = await tools()
    try:
        bus = Bus()
        pull = json.dumps({"tool": "page.get", "args": {"ref": "cd"}})            # "cd" is no identifier: asked once more, then the pull of d1
        g = FakeLLM([{"tag": "genius.ideas", "match": "Result of page.get", "reply": final(outcome="answered", short="Try the variance."), "once": True},
                     {"tag": "genius.ideas", "match": "could not be run", "reply": json.dumps({"tool": "page.get", "args": {"ref": "d1"}}), "once": True},
                     {"tag": "genius.ideas", "match": "", "reply": pull}], ledger)
        v = FakeLLM([{"tag": "verifier.steps", "match": "", "reply": json.dumps({"verdict": "pass", "objections": [], "resolved": []})}], ledger)
        r = await genius.answer(bus, g, v, tl, {**DEFN, "ref": "d1"}, [{**CLAIM, "ref": "cq"}, {**DEFN, "ref": "d1"}], mode="ideas", budget={"tool_calls": 0, "page_calls": 2})
        assert r["outcome"] == "answered" and [t["tool"] for t in r["tools"]] == ["page.get"] and r["ceilings"]["toolCalls"] == 0
        assert "page.get" in g.calls[0]["last"] or "page.get" in json.dumps(g.calls)             # the offer reached the model
    finally:
        await srv.close()


class Thinker(FakeLLM):
    """A model that reasons through its whole budget, twice, on the first attempt."""

    async def chat(self, messages, *, tag="", **kw):
        if tag in ("genius", "genius.ideas"):
            self.calls.append({"tag": tag, "last": messages[-1]["content"][:4000]})
            return {"content": None, "error": "all reasoning, twice: 48000 and then 48000 of 48000 tokens, no answer written",
                    "usage": None, "cost": 0.0, "seconds": 0.0}
        return await super().chat(messages, tag=tag, **kw)


async def test_no_answer_is_said_as_such_and_a_second_attempt_tries_the_opposite():
    srv, tl, ledger = await tools()
    try:
        claim = {**CLAIM, "kind": "claim", "prose": "For every k the value M occurs once."}
        found = final(outcome="ill-posed", short="False: all a_i = 2 and i = 1, j = 2 keep M = 2 at positions 2 to N.", testable=None)
        g = Thinker([{"tag": "genius.ideas.opposite", "match": "", "reply": found}], ledger)
        v = FakeLLM([{"tag": "verifier.steps", "match": "", "reply": json.dumps({"verdict": "pass", "objections": [], "resolved": []})}], ledger)
        r = await genius.answer(Bus(), g, v, tl, claim, [claim], mode="ideas")
        second = next(c for c in g.calls if c["tag"] == "genius.ideas.opposite")
        assert "Suppose the claim is false as written" in second["last"]
        assert "whole budget twice (48000 tokens)" in second["last"]
        assert r["outcome"] == "ill-posed" and r["short"].startswith("False:")
        assert r["note"].startswith("The first attempt wrote no answer (the model reasoned through its whole budget twice")

        g = Thinker([{"tag": "genius.ideas.opposite", "match": "", "reply": "still nothing readable"}], ledger)
        r = await genius.answer(Bus(), g, v, tl, claim, [claim], mode="ideas")
        assert r["outcome"] == "unanswered" and r["short"].startswith("No answer was written: the model reasoned through its whole budget")
        assert "a second attempt that looked for a counterexample wrote none either" in r["short"]
    finally:
        await srv.close()


def test_the_opposite_of_a_question_is_its_smallest_cases():
    assert "smallest instances" in genius.opposite("question", "x") and "Suppose the claim is false" in genius.opposite("claim", "x")
    assert genius.no_answer("the model did not answer: HTTP 502: bad gateway") == "HTTP 502: bad gateway"


CLAIM_ROW = {"id": "cc", "short": "d5", "kind": "claim", "prose": "The rotation group of the glued solid is $D_5$.", "symbols": {}}


async def test_ideas_on_a_claim_is_read_as_a_plan_revised_for_an_easier_route_and_keeps_the_critic_s_suggestions():
    # an Ideas reply read as a proof goes out with objections unanswered, mostly "not demonstrated"; a plan is read as a
    # plan, and an easier route is worth a revision
    srv, tl, ledger = await tools()
    try:
        bus = Bus()
        g = FakeLLM([{"tag": "genius.ideas", "match": "", "reply": final(short="by the centroid of S", claim_from=["s1"])},
                     {"tag": "genius.revise", "match": "", "reply": final(short="by the extreme points of conv S", claim_from=["s1"])}], ledger)
        v = FakeLLM([{"tag": "verifier.steps", "match": "", "once": True, "reply": json.dumps({"verdict": "pass", "objections": [], "resolved": [],
                         "suggestions": [{"step": 1, "text": "The centroid of a solid needs measure theory; use the extreme points of its hull."}]})},
                     {"tag": "verifier.steps", "match": "", "reply": json.dumps({"verdict": "pass", "objections": [], "resolved": [],
                         "suggestions": [{"step": None, "text": "Prove the case of the standard model first."}]})}], ledger)
        r = await genius.answer(bus, g, v, tl, CLAIM_ROW, [CLAIM_ROW], mode="ideas", budget={})
        assert r["rounds"] == 2 and r["short"] == "by the extreme points of conv S" and r["claimFrom"] == ["s1"]
        assert "PROOF PLAN" in v.prompts[0] and "[uses:" not in v.calls[0]["last"]
        assert "The answer follows from: s1" in v.calls[0]["last"]
        revise = next(c for c in g.calls if c["tag"] == "genius.revise")["last"]
        assert "The Critic also suggests" in revise and "extreme points of its hull" in revise
        assert r["suggestions"] == [{"step": None, "text": "Prove the case of the standard model first.", "round": 2}]
        # Ideas on a question is not a plan: one reading, as before
        r = await genius.answer(bus, FakeLLM([{"tag": "genius.ideas", "match": "", "reply": final()}], ledger), v, tl, CLAIM, [CLAIM], mode="ideas")
        assert r["rounds"] == 1 and "PROOF PLAN" not in v.prompts[-1]
    finally:
        await srv.close()


def test_short_answer_is_never_cut():
    """A Genius reply's short answer is stored whole, never cut at a fixed length such as 600 characters. The prompt
    asks for one or two sentences; whatever comes back is kept whole."""
    from agents import prompts
    sentence = ("For a causal mask the rows satisfy $\\|A_{M_{\\text{causal}}} - A_{M_\\varepsilon}\\|_F < \\sqrt{2n}\\,\\varepsilon$, "
                "where $\\varepsilon$ bounds the leaked mass per row. ")
    short = (sentence * 12).strip()
    assert len(short) > 1400
    d = parse_genius(final(short=short))
    assert d["short"] == short and "[cut:" not in d["short"]
    for p in (prompts.GENIUS, prompts.GENIUS_QUICK, prompts.ATTACK):
        assert "one or two sentences, at most 50 words" in p
    assert "`short` is your one best suggestion, in one or two sentences, at most 50 words" in prompts.GENIUS_IDEAS


LONG_PAGE = [{"id": f"cl{i}", "ref": f"c{i + 10}", "short": f"l{i}", "kind": "claim", "prose": f"long row {i}: " + "w " * 200,
              "marks": ["open"], "place": i} for i in range(60)]
LAST_ROW = "long row 59: " + " ".join(["w"] * 200)


def _read(llm) -> str:
    return json.dumps([s["messages"] for s in llm.sent], ensure_ascii=False)


async def test_the_quick_stage_and_its_reading_read_a_long_page_whole():
    """Neither the quick answer nor the Critic's quick reading has page tools: both read the index whole (R-111)."""
    srv, tl, ledger = await tools()
    try:
        g = FakeLLM([{"tag": "genius.quick", "match": "", "reply": QUICK}], ledger)
        v = FakeLLM([AGREE], ledger)
        r = await genius.answer(Bus(), g, v, tl, CLAIM, [CLAIM, *LONG_PAGE])
        assert r["stage"] == "quick" and g.unreadable == [] and v.unreadable == []
        assert LAST_ROW in _read(g) and LAST_ROW in _read(v)
    finally:
        await srv.close()


async def test_a_program_the_critic_asks_for_reads_a_long_page_whole():
    """The Experimenter's fix turns have no page tools, so its task holds the index whole (R-111)."""
    srv, tl, ledger = await tools()
    try:
        g = FakeLLM([{"tag": "genius", "match": "", "reply": final()}], ledger)
        v = FakeLLM([{"tag": "verifier.refute", "match": "", "reply": json.dumps({"restated_faithfully": True, "testable": True, "experiment": "sample Var|B_θ|/n", "suspect": []})},
                     {"tag": "verifier.steps", "match": "", "reply": json.dumps({"verdict": "objections", "objections": [], "resolved": []})}], ledger)
        await genius.answer(Bus(), g, v, tl, CLAIM, [CLAIM, DEFN, *LONG_PAGE], budget={"rounds": 1})
        exp = tl["experimenter_llm"]
        assert exp.sent and exp.unreadable == [] and LAST_ROW in _read(exp)
    finally:
        await srv.close()
