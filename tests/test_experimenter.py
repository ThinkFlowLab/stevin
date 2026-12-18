"""The Experimenter against a scripted model and the fake sandbox (fast: nothing runs, nothing is confined here;
tests/test_sandbox_slow.py has the walls)."""

import json

from aiohttp.test_utils import TestServer

from agents import experimenter
from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.schemas import evidence_text, extract_program, parse_result_line
from sandbox.client import SandboxClient
from server.store import validate
from tests.fake_agents import fake_sandbox_app, program

OK = {"status": "no counterexample", "bound": "every A ⊆ {1,…,16} with |A| ≤ 6", "checked": 14892, "counterexample": None}


class Bus:
    def __init__(self):
        self.events = []

    async def append(self, ev):
        ev = {"board": "t", "page": "1", "t0": 1, **ev}
        assert validate(ev) is None, validate(ev)          # what the server would say
        self.events.append(ev)
        return ev


async def sandbox():
    srv = TestServer(fake_sandbox_app())
    await srv.start_server()
    return srv, SandboxClient(f"http://127.0.0.1:{srv.port}")


def test_every_language_the_container_runs_is_offered_to_the_experimenter_and_read_from_its_reply():
    from agents.experimenter import OTHERS, languages_told
    from sandbox.docker import LANGUAGES
    from server.report_tex import LANG_EXT
    assert set(OTHERS) == set(LANGUAGES) == set(LANG_EXT) - {"python"}
    for lang in LANGUAGES:
        assert f"```{lang}" in languages_told(["python", *LANGUAGES])
        assert extract_program(f"```{lang}\n1;\n```") == (lang, "1;\n")


def test_the_page_text_is_composed_from_the_numbers_not_by_the_model():
    assert evidence_text(OK) == "no counterexample: every A ⊆ {1,…,16} with |A| ≤ 6 · 14 892 cases · evidence"
    ce = evidence_text({"status": "counterexample", "counterexample": "A = {1, 2, 3}", "notes": "THIS PROVES THE CLAIM IS FALSE"})
    assert ce == "counterexample A = {1, 2, 3} · not kernel-checked" and "PROVES" not in ce
    assert len(evidence_text({"status": "counterexample", "counterexample": "x" * 500})) <= 160
    assert evidence_text({"status": "value", "value": "1/12"}) == "computed 1/12 · not kernel-checked"
    assert parse_result_line('{"status": "proved"}') is None and parse_result_line("junk\n") is None
    assert parse_result_line('noise\n{"status": "agrees", "value": "B = {1, 4}"}\n')["status"] == "agrees"
    assert extract_program("```sage\nfactor(6)\n```") == ("sage", "factor(6)\n") and extract_program("```bash\nrm -rf /\n```") is None


async def test_a_failing_program_goes_back_to_the_model_and_the_second_lands():
    srv, sb = await sandbox()
    try:
        llm = FakeLLM([{"tag": "experimenter", "match": "", "reply": program(OK, marker="# FAIL_ONCE")},
                       {"tag": "experimenter.fix", "match": "", "reply": program(OK)}], Ledger())
        notes = []

        async def progress(t):
            notes.append(t)
        res = await experimenter.experiment(llm, sb, "Statement to test: …", purpose="examples", progress=progress)
        assert res["status"] == "no counterexample" and res["turns"] == 2 and res["checked"] == 14892
        assert res["text"].startswith("no counterexample: every A") and res["sandbox"]["backend"] == "fake"
        assert "ZeroDivisionError" in json.dumps([c for c in llm.calls]) or len(llm.calls) == 2
        assert notes[0].startswith("writing a program") and any("sandbox" in n for n in notes) and any("fixing" in n for n in notes)
    finally:
        await srv.close()


async def test_every_path_ends_in_evidence_and_nothing_carries_a_mark():
    srv, sb = await sandbox()
    try:
        bus = Bus()
        claim = {"id": "c1", "short": "sum-free", "prose": "Every finite A has a sum-free subset of size ≥ |A|/3.", "kind": "claim", "symbols": {}}
        example = {"id": "c2", "short": "ex", "prose": "A = {1,…,5}, θ = 0.4 gives B = {1, 4}.", "kind": "example", "dependsOn": ["sum-free"]}
        llm = FakeLLM([{"tag": "experimenter", "match": "worked this example", "reply": program({"status": "agrees", "value": "B = {1, 4}",
                                                                                               "checks": [{"name": "B", "got": "{1, 4}", "claimed": "{1, 4}", "ok": True}]})},
                       {"tag": "experimenter", "match": "", "reply": program(OK)}], Ledger())
        evs = await experimenter.test(bus, llm, sb, claim, [claim, example], verb="test examples", budget={"turns": 2}, request_id="rq1")
        assert [(e["purpose"], e["status"]) for e in evs] == [("own-example", "agrees"), ("examples", "no counterexample")]
        assert evs[0]["exampleId"] == "c2" and "requestId" not in evs[0] and evs[1]["requestId"] == "rq1"   # the last one closes the tap
        assert evs[0]["text"] == "your example checks out: B = {1, 4}" and "RESULT" in evs[1]["code"]
        # a program that never works: still one evidence event, saying so (R-49)
        dead = FakeLLM([{"tag": tag, "match": "", "reply": program(OK, marker="# TIMEOUT")} for tag in ("experimenter", "experimenter.fix")], Ledger())
        evs = await experimenter.test(bus, dead, sb, claim, [claim], verb="more examples", budget={"turns": 2, "wall_s": 5}, request_id="rq2")
        assert [(e["status"], e["turns"]) for e in evs] == [("failed", 2)] and "wall clock" in evs[0]["text"]
        # a sandbox that is down: said at once, no further turns
        gone = await experimenter.experiment(dead, SandboxClient("http://127.0.0.1:9"), "x", purpose="examples", turns=4)
        assert gone["status"] == "failed" and gone["turns"] == 1 and "unreachable" in gone["text"]
    finally:
        await srv.close()


# ---- a reported counterexample is re-checked before the page may call it one ----

CE = {"status": "counterexample", "bound": "Riemann sums, n in {1,…,16384}", "checked": 1, "counterexample": "n=1: bounds [0, 0] do not contain 16/3",
      "value": "16/3", "notes": "exact symbolic integration confirms 16/3"}


def verdict(v, why="evaluated"):
    return program({"verdict": v, "why": why})


async def test_a_counterexample_that_is_no_instance_goes_back_and_the_corrected_test_lands():
    """A true statement about an integral, "refuted" at the test's own parameter n=1, goes back for a corrected test."""
    srv, sb = await sandbox()
    try:
        llm = FakeLLM([{"tag": "experimenter", "match": "", "reply": program(CE)},
                       {"tag": "experimenter.confirm", "match": "", "reply": verdict("not an instance", "the statement has no n; the integral is 16/3")},
                       {"tag": "experimenter.fix", "match": "It is withdrawn", "reply": program(OK)}], Ledger())
        res = await experimenter.experiment(llm, sb, "Statement to test (claim): the integral is 16/3", purpose="examples")
        assert res["status"] == "no counterexample" and res["turns"] == 2 and not res.get("withdrawn")
        assert [(r["counterexample"][:3], r["verdict"]) for r in res["rechecks"]] == [("n=1", "not an instance")]
        assert [c["tag"] for c in llm.calls] == ["experimenter", "experimenter.confirm", "experimenter.fix"]
        ev = experimenter.evidence_event("c1", res)
        assert validate({"board": "t", "page": "1", "t0": 1, **ev}) is None and ev["rechecks"][0]["code"]
    finally:
        await srv.close()


async def test_the_second_program_sees_the_statement_and_the_witness_and_nothing_of_the_first_program():
    srv, sb = await sandbox()
    try:
        seen = []

        class Spy(FakeLLM):
            async def chat(self, messages, **kw):
                if kw.get("tag") == "experimenter.confirm":
                    seen.append(list(messages))             # as sent: the list grows afterwards
                return await super().chat(messages, **kw)
        llm = Spy([{"tag": "experimenter", "match": "", "reply": program({**CE, "counterexample": "A = {1, 2, 3}"}, marker="# SECRET_OF_THE_FIRST")},
                   {"tag": "experimenter.confirm", "match": "", "reply": verdict("confirmed", "1 + 2 = 3 lies in A")}], Ledger())
        res = await experimenter.experiment(llm, sb, "Statement to test (claim): A is sum-free", purpose="examples")
        assert res["status"] == "counterexample" and res["counterexample"] == "A = {1, 2, 3}" and res["rechecks"][0]["verdict"] == "confirmed"
        assert res["text"] == "counterexample A = {1, 2, 3} · re-run by a second program · not kernel-checked" and len(res["text"]) <= 160
        said = json.dumps(seen[0])
        assert "A is sum-free" in said and "A = {1, 2, 3}" in said and "SECRET_OF_THE_FIRST" not in said and len(seen[0]) == 2
    finally:
        await srv.close()


async def test_an_unconfirmed_counterexample_ends_inconclusive_and_is_never_shown_as_one():
    srv, sb = await sandbox()
    try:
        for second in (verdict("not confirmed", "the statement holds there"), "no program here"):      # refuted twice; or a re-check that never ran
            llm = FakeLLM([{"tag": "experimenter", "match": "", "reply": program(CE)}, {"tag": "experimenter.fix", "match": "", "reply": program(CE)},
                           {"tag": "experimenter.confirm", "match": "", "reply": second}], Ledger())
            res = await experimenter.experiment(llm, sb, "Statement to test (claim): …", purpose="refute")
            assert res["status"] == "inconclusive" and res["counterexample"] is None and res["withdrawn"].startswith("n=1")
            assert res["text"].startswith("inconclusive: a reported counterexample (n=1") and len(res["text"]) <= 160
            assert len(res["rechecks"]) == (2 if "verdict" in second else 1)
            assert validate({"board": "t", "page": "1", "t0": 1, **experimenter.evidence_event("c1", res)}) is None
    finally:
        await srv.close()


async def test_a_result_that_contradicts_itself_goes_back_without_a_second_program():
    from agents.schemas import result_flaw
    assert result_flaw({"status": "counterexample", "counterexample": None}) and result_flaw({"status": "no counterexample", "counterexample": "A = {1}"})
    assert result_flaw(OK) is None and result_flaw(CE) is None
    srv, sb = await sandbox()
    try:
        llm = FakeLLM([{"tag": "experimenter", "match": "", "reply": program({"status": "counterexample", "counterexample": None})},
                       {"tag": "experimenter.fix", "match": "no counterexample is given", "reply": program(OK)}], Ledger())
        res = await experimenter.experiment(llm, sb, "Statement to test (claim): …", purpose="examples")
        assert res["status"] == "no counterexample" and "rechecks" not in res and [c["tag"] for c in llm.calls] == ["experimenter", "experimenter.fix"]
    finally:
        await srv.close()


async def test_the_first_turn_may_pull_a_row_from_the_page_before_the_program():
    from agents.tools import page_tools
    from tests.test_tools import Bus as PageBus
    srv, sb = await sandbox()
    try:
        llm = FakeLLM([{"tag": "experimenter", "match": "Result of page.get", "reply": program(OK)},
                       {"tag": "experimenter", "match": "", "reply": json.dumps({"tool": "page.get", "args": {"ref": "c1"}})}], Ledger())
        res = await experimenter.experiment(llm, sb, "Statement to test: …", purpose="examples", tools=page_tools(PageBus(), page="1"), page_calls=2)
        assert res["status"] == "no counterexample" and res["turns"] == 1 and len(llm.calls) == 2
        assert "c1 (claim) [proved]: the arc is sum-free" in llm.calls[1]["last"]
        res = await experimenter.experiment(FakeLLM([{"tag": "experimenter", "match": "", "reply": program(OK)}], Ledger()), sb, "Statement to test: …", purpose="examples")
        assert res["status"] == "no counterexample" and res["turns"] == 1           # without the page tools nothing changes
    finally:
        await srv.close()


async def test_a_failed_program_is_kept_on_the_row():
    """Programs killed at the 60 s wall must be readable afterwards, not overwritten by each turn's code. Every failed
    program is kept, with why it failed and what it printed."""
    srv, sb = await sandbox()
    try:
        llm = FakeLLM([{"tag": "experimenter", "match": "", "reply": program(OK, marker="# FAIL_ONCE")},
                       {"tag": "experimenter.fix", "match": "", "reply": program(OK)}], Ledger())
        res = await experimenter.experiment(llm, sb, "Statement to test: …", purpose="examples")
        assert len(res["failed"]) == 1 and "# FAIL_ONCE" in res["failed"][0]["code"] and res["failed"][0]["problem"].startswith("It exited")
        bus = Bus()
        await experimenter.append_evidence(bus, "c1", res)
        kept = [e for e in bus.events if e["type"] == "output" and e.get("tool", "").startswith("failed program")]
        assert len(kept) == 1 and "# FAIL_ONCE" in kept[0]["text"] and "Turn 1, did not produce a result: It exited" in kept[0]["text"]
        assert bus.events[-1]["type"] == "evidence" and "failed" not in bus.events[-1]
    finally:
        await srv.close()


def test_the_experimenter_is_told_to_estimate_and_ramp_under_ten_seconds():
    """Estimate the complexity first, exponential when unsure; start
    trivially small; grow the size while timing; aim under 10 seconds; the 60 s wall stays the hard limit."""
    from agents.prompts import EXPERIMENTER, EXPERIMENTER_FIX
    sys_ = EXPERIMENTER.format(cores=4, wall_s=60, page_tools="", languages="")
    assert "assume it is exponential" in sys_ and "under 10 seconds" in sys_ and "killed after 60 seconds" in sys_
    assert "trivially small" in EXPERIMENTER_FIX and "stop before 10 seconds" in EXPERIMENTER_FIX


async def test_the_experimenter_is_told_the_threads_and_the_languages_its_sandbox_grants():
    """The CPU threads are the sandbox's slice, shared by its runs (`cpuQuotaPercent` // 100), and only the languages its
    `/info` lists are offered; without them, only Python, since a run in another language is refused with no fix turn."""
    import os
    for info, threads, said in (({"limits": {"cpuQuotaPercent": 300}, "languages": ["python", "gap", "gp", "maxima"]}, 3,
                                 ("gap", "gp", "maxima")),
                                ({"limits": {"cpuQuotaPercent": 700}, "languages": ["python", "gap", "gp", "maxima", "sage", "singular"]}, 7,
                                 ("sage", "gap", "gp", "maxima", "singular")),
                                (None, os.cpu_count() or 1, ())):
        srv = TestServer(fake_sandbox_app(info))
        await srv.start_server()
        try:
            sb = SandboxClient(f"http://127.0.0.1:{srv.port}")
            llm = FakeLLM([{"tag": "experimenter", "match": "", "reply": program(OK)}], Ledger())
            await experimenter.experiment(llm, sb, "Test it.", purpose="examples")
            told = llm.prompts[0]
            assert f"at most {threads} CPU threads, shared with the runs beside it," in told, info
            assert ("Only ```python runs on this installation." in told) is (not said) and ("Installed here as well" in told) is bool(said)
            assert tuple(x for x in experimenter.OTHERS if f"```{x} (" in told) == said, info
        finally:
            await srv.close()


async def test_a_program_that_prints_past_what_the_sandbox_keeps_is_told_why_its_result_was_lost():
    """The sandbox keeps the first `output_kb` of each stream; a result line past it is lost, and the fix turn says so,
    with the number the rules give."""
    from agents.prompts import EXPERIMENTER
    from sandbox.chain import Limits
    kb = Limits().output_kb
    assert f"only the first {kb} kB of output is kept, and a result line after that is lost" in EXPERIMENTER
    assert f"It printed more than {kb} kB; only the first {kb} kB is kept" in experimenter.TRUNCATED
    srv, sb = await sandbox()
    try:
        llm = FakeLLM([{"tag": "experimenter", "match": "", "reply": program(OK, marker="# FLOOD")},
                       {"tag": "experimenter.fix", "match": "", "reply": program(OK)}], Ledger())
        res = await experimenter.experiment(llm, sb, "Test it.", purpose="examples")
        fix = [c for c in llm.calls if c["tag"] == "experimenter.fix"][0]["last"]
        assert fix.startswith("The program did not produce a result. " + experimenter.TRUNCATED)
        assert res["status"] == "no counterexample"
    finally:
        await srv.close()


# ---- a re-run of an example: the status is its checks', and a disagreement is recomputed by a second program ----

SEEDED = "Recompute the example: least squares on a 200x30 matrix from default_rng(42); reported residual 0.318048, rank 30."
MATCHED = [{"name": "residual", "got": "0.318048", "claimed": "0.318048", "ok": True},
           {"name": "rank", "got": "30", "claimed": "30", "ok": True}]


async def test_a_disagrees_over_checks_that_all_match_is_agrees_and_no_second_program_runs():
    """The program prints "disagrees" while every check it computed matches, arguing from what it expected a random
    draw to be: the status is the checks', agrees, and nothing is sent to a second program."""
    srv, sb = await sandbox()
    try:
        llm = FakeLLM([{"tag": "experimenter", "match": "", "reply": program(
            {"status": "disagrees", "value": "residual 0.318048, rank 30", "checks": MATCHED,
             "notes": "||b|| = 194.6 where about 173 was expected: internally inconsistent"})}], Ledger())
        res = await experimenter.experiment(llm, sb, SEEDED, purpose="refute")
        assert res["status"] == "agrees" and "the program said disagrees, and its checks say agrees" in res["notes"]
        assert [c["tag"] for c in llm.calls] == ["experimenter"] and not res.get("rechecks")
        assert res["text"].startswith("your example checks out")
    finally:
        await srv.close()


async def test_a_disagreement_stands_only_when_a_second_program_recomputes_it():
    srv, sb = await sandbox()
    try:
        wrong = [{"name": "residual", "got": "0.318048", "claimed": "0.3", "ok": False}, MATCHED[1]]
        llm = FakeLLM([{"tag": "experimenter", "match": "", "reply": program({"status": "disagrees", "checks": wrong})},
                       {"tag": "experimenter.confirm", "match": "said not to match", "reply": verdict("confirmed", "0.318048 is not 0.3")}],
                      Ledger())
        res = await experimenter.experiment(llm, sb, SEEDED, purpose="refute")
        assert res["status"] == "disagrees" and res["rechecks"][0]["verdict"] == "confirmed"
        assert res["text"] == "your example does not check out: residual: computed 0.318048, stated 0.3 · recomputed by a second program"
        ev = experimenter.evidence_event("c1", res)
        assert validate({"board": "t", "page": "1", "t0": 1, **ev}) is None
    finally:
        await srv.close()


async def test_a_disagreement_a_second_program_does_not_confirm_goes_back_and_the_corrected_run_lands():
    srv, sb = await sandbox()
    try:
        wrong = [{"name": "residual", "got": "0.3170", "claimed": "0.318048", "ok": False}]
        llm = FakeLLM([{"tag": "experimenter", "match": "", "reply": program({"status": "disagrees", "checks": wrong})},
                       {"tag": "experimenter.confirm", "match": "", "reply": verdict("not confirmed", "recomputed 0.318048")},
                       {"tag": "experimenter.fix", "match": "does not check out", "reply": program({"status": "agrees", "checks": MATCHED})}],
                      Ledger())
        res = await experimenter.experiment(llm, sb, SEEDED, purpose="refute")
        assert res["status"] == "agrees" and [c["tag"] for c in llm.calls] == ["experimenter", "experimenter.confirm", "experimenter.fix"]
        assert "a second program recomputed the values" in llm.calls[-1]["last"]
    finally:
        await srv.close()


async def test_a_figure_read_off_its_drawing_is_never_shown_wrong():
    """Points read off a drawn figure are estimates: a check from them is inconclusive, and no second program runs."""
    srv, sb = await sandbox()
    try:
        llm = FakeLLM([{"tag": "experimenter", "match": "", "reply": program(
            {"status": "disagrees", "source": "image", "value": "polyfit m=0.65 c=1.25; plotted m=0.6 c=1.2",
             "checks": [{"name": "slope", "got": "0.65", "claimed": "0.6", "ok": False}]})}], Ledger())
        res = await experimenter.experiment(llm, sb, "Check the figure f1: the least-squares line through its points.", purpose="refute")
        assert res["status"] == "inconclusive" and "read off the drawn figure" in res["notes"] and not res.get("rechecks")
        assert [c["tag"] for c in llm.calls] == ["experimenter"]
    finally:
        await srv.close()


async def test_an_example_without_checks_goes_back_for_them():
    srv, sb = await sandbox()
    try:
        llm = FakeLLM([{"tag": "experimenter", "match": "", "reply": program({"status": "agrees", "value": "30"})},
                       {"tag": "experimenter.fix", "match": "must list its checks", "reply": program({"status": "agrees", "checks": MATCHED})}],
                      Ledger())
        res = await experimenter.experiment(llm, sb, SEEDED, purpose="refute")
        assert res["status"] == "agrees" and res["turns"] == 2
    finally:
        await srv.close()


def test_a_rows_figures_are_told_with_the_programs_that_drew_them():
    from agents.figure import programs_told
    evs = [{"type": "figure", "id": "fg-1", "claimId": "c-q", "caption": "least squares", "code": "xs = [0, 1, 2, 3, 4]\nys = [1, 2, 2, 4, 3]"},
           {"type": "figure", "id": "fg-2", "claimId": "c-other", "caption": "elsewhere", "code": "print(1)"},
           {"type": "figure", "id": "fg-3", "claimId": "c-q", "caption": "by hand"}]
    told = programs_told(evs, "c-q")
    assert "least squares" in told and "ys = [1, 2, 2, 4, 3]" in told and "re-run it" in told
    assert "elsewhere" not in told and "by hand" not in told and programs_told(evs, "c-none") == ""


def test_the_program_author_and_the_chair_are_told_there_is_no_gpu():
    from agents.prompts import CHAIR, EXPERIMENTER
    assert "no GPU" in EXPERIMENTER.format(cores=4, wall_s=60, languages="", page_tools="")
    assert "Programs run on CPUs only, without PyTorch: offer a GPU computation on the CPU, or decline it and point to a coding agent on this computer, through MCP (below)." in CHAIR


async def test_a_python_fence_that_imports_sage_runs_as_sage_where_the_container_is():
    """Without the container it stays Python, whose error the model can mend; Sage's own numbers are made json's."""
    from agents.experimenter import SAGE_JSON
    from sandbox.client import SandboxClient as Client
    code = "import json\nfrom sage.all import QQ\nprint(json.dumps({'checked': 2}))"
    for languages, lang, ran in ((["python", "sage"], "sage", SAGE_JSON + code + "\n"), (["python"], "python", None)):
        srv = TestServer(fake_sandbox_app({"languages": languages}))
        await srv.start_server()
        try:
            sent = []

            class Recording(Client):
                async def run(self, code, language="python", **kw):
                    sent.append((language, code))
                    return {"exit": 0, "stdout": '{"status": "value", "value": "1", "checked": 1}', "stderr": ""}
            llm = FakeLLM([{"tag": "experimenter", "match": "", "reply": f"```python\n{code}\n```"}], Ledger())
            res = await experimenter.experiment(llm, Recording(f"http://127.0.0.1:{srv.port}"), "Test it.", purpose="examples")
            assert sent[0][0] == lang == res["language"] and code in sent[0][1]
            if ran:
                assert sent[0][1] == ran == res["code"]
        finally:
            await srv.close()


def test_every_evidence_text_fits_the_servers_bound_with_its_tail_kept():
    long = "URL exists: https://arxiv.org/abs/2608.13637: computed False, stated exists; " * 4
    texts = [evidence_text({"status": "disagrees", "value": long}, confirmed=True),
             evidence_text({"status": "counterexample", "counterexample": long}, confirmed=True),
             evidence_text({"status": "no counterexample", "bound": long, "checked": 10 ** 12}),
             evidence_text({"status": "agrees", "value": long}), evidence_text({"status": "value", "value": long}),
             evidence_text({"status": "inconclusive", "withdrawn": long}), evidence_text({"status": "inconclusive", "notes": long})]
    for t in texts:
        assert len(t) <= 160 and not validate({"type": "evidence", "id": "e", "claimId": "c", "author": "experimenter",
                                                "purpose": "refute", "status": "inconclusive", "text": t,
                                                "board": "b", "page": "1"}) , t
    assert texts[0].endswith(" · recomputed by a second program") and texts[1].endswith(" · re-run by a second program · not kernel-checked")
