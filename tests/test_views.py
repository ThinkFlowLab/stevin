"""What a model reads of one output, and how it reads the rest (agents/views.py):
one cut per kind with a marker and a handle, the whole kept as an `output` event, `more`, `grep` and `page.proof`. Fast."""

import asyncio
import json

from agents import views
from agents.context import row_out
from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.told import Counting, Told
from agents.tools import page_tools, run_with_tools
from server.store import fold, validate


def long_row(steps=40, proved=True):
    rec = {"statement": {"id": "st", "lean": "theorem c : True := by\n  sorry\n", "readback": "true"}, "signature": {"statementId": "st"},
           "replies": {"ideas": {"outcome": "answered", "short": "S", "steps": [{"item": f"s{i}", "label": "derived", "text": "x" * 200} for i in range(steps)]}}}
    if proved:
        rec.update(certificate={"id": "ce", "solution": "theorem c : True := trivial", "axioms": ["propext"]}, breakdown={"text": "trivially"})
    return {"id": "c", "ref": "c1", "kind": "claim", "prose": "the claim", "marks": ["proved"] if proved else ["open"], "record": rec}


def test_a_row_that_fits_its_limit_arrives_whole_and_a_longer_one_loses_whole_sections_with_a_marker():
    short = row_out(long_row(steps=20))
    assert len(short.text) < views.limit("row") and views.view(short, handle="out-0") == short.text
    big = row_out(long_row(steps=60))
    shown = views.view(big, handle="out-abc")
    assert len(big.text) > views.limit("row") and len(shown) <= views.limit("row") + 300
    assert "kernel: accepted" in shown and "breakdown by the Critic" in shown and "relies on no other row" in shown      # kept parts
    assert "the Genius's ideas" in shown.split("[cut:")[1] and 'more("out-abc")' in shown and 'grep("out-abc"' in shown


def test_program_output_keeps_its_start_and_its_end():
    text = "START\n" + "\n".join(f"line {i}" for i in range(3000)) + "\nTraceback: the error at the end"
    shown = views.view(text, "program", "out-1")
    assert shown.startswith("START") and shown.endswith("the error at the end") and "[cut: characters" in shown and 'more("out-1", ' in shown


def test_a_cut_without_a_kept_copy_says_so():
    assert "the rest was not kept" in views.view("y\n" * 5000, "search")


def test_more_and_grep_read_a_window_and_the_matching_lines():
    text = "\n".join(f"line {i}: {'lemma foo' if i == 700 else 'nothing'}" for i in range(2000))
    w = views.window(text, 0, "other", "out-x")
    assert w.startswith("[out-x: characters 0 to 4 000") and 'more("out-x", 4000)' in w
    assert views.window(text, len(text) - 10, "other", "out-x").endswith("[the end]")
    g = views.grep(text, "lemma foo", "out-x")
    assert g.startswith("1 matching line of 2 000") and "701: line 700: lemma foo" in g and "699- line 698" in g
    assert views.grep(text, "[unbalanced", "out-x").startswith("No line")             # not a regex: taken as written


def test_a_proved_row_says_which_rows_its_proof_relies_on():
    row = long_row(steps=1)
    assert "the proof relies on no other row" in row_out(row).text
    row["record"]["certificate"]["assumes"] = ["c-3", "c-4"]
    claims = [row, {"id": "c-3", "ref": "c3"}, {"id": "c-4", "ref": "c4"}]
    assert "the proof relies on c3, c4, each proved on its own" in row_out(row, claims=claims).text


class Bus:
    """The page tools' reads and the appends of `output` events, kept so that `more` and `grep` find them."""
    page = "1"

    def __init__(self, claims):
        self.claims, self.appended = claims, []

    async def state(self):
        return {"claims": self.claims}

    async def state_of(self, page):
        return {"claims": self.claims}

    async def pages(self):
        return ["1"]

    async def append(self, ev):
        self.appended.append(ev)
        return ev

    async def event(self, eid):
        return next((e for e in self.appended if e.get("id") == eid), None)


def test_a_long_reply_is_kept_whole_read_cut_and_read_further_with_more_and_grep():
    """A record of 6 013 characters is not cut at 3 500 by the loop with no marker."""
    row = long_row(steps=60)
    bus = Bus([row])
    handle = views.handle_of(row_out(row, claims=[row]).text)
    llm = FakeLLM([{"tag": "t", "match": "grep(", "once": True, "reply": json.dumps({"tool": "grep", "args": {"handle": handle, "pattern": "s59"}})},
                   {"tag": "t", "match": "matching line", "once": True, "reply": json.dumps({"tool": "more", "args": {"handle": handle, "from": "100"}})},
                   {"tag": "t", "match": "characters 100 to", "reply": "FINAL"},
                   {"tag": "t", "match": "", "once": True, "reply": json.dumps({"tool": "page.get", "args": {"ref": "c1"}})}], Ledger())
    told = Told()
    r, why = asyncio.run(run_with_tools(Counting(llm, told), [{"role": "user", "content": "go"}], page_tools(bus, page="1"), tag="t"))
    assert r["content"] == "FINAL", why
    kept = [e for e in bus.appended if e["type"] == "output"]
    assert [e["id"] for e in kept] == [handle] and kept[0]["kind"] == "row" and kept[0]["chars"] == len(kept[0]["text"])
    assert validate(dict(kept[0], board="t", page="1", author="agents", t0=1)) is None
    get, g, m = told.pulled
    assert get["tool"] == "page.get" and get["read"] < get["chars"] and get["handle"] == handle and get["kind"] == "row"
    assert g["tool"] == "grep" and m["tool"] == "more" and "handle" not in g        # a view of a kept output is not kept again


def test_page_proof_reads_the_accepted_proof_and_says_when_there_is_none():
    row = long_row(steps=1)
    proof = next(t for t in page_tools(Bus([row]), page="1") if t.name == "page.proof")
    out = asyncio.run(proof.handler({"ref": "c1"}))
    assert out.kind == "proof" and "theorem c : True := trivial" in out.text
    open_row = long_row(steps=1, proved=False)
    assert "has no proof the kernel accepted" in asyncio.run(next(t for t in page_tools(Bus([open_row]), page="1") if t.name == "page.proof").handler({"ref": "c1"}))


def test_an_output_event_is_validated_never_folded_and_left_out_of_the_timeline():
    from server.timeline import timeline
    ev = dict(views.output_event("x" * 900, "program", "c"), board="t", page="1", author="agents", t0=1, seq=1, ts=1)
    assert validate(ev) is None
    assert validate({**ev, "id": "out-zz"}) and validate({**ev, "kind": "poem"})
    st = fold([ev])
    assert st["claims"] == [] and "x" * 50 not in json.dumps(st)
    assert "x" * 50 not in timeline([ev])


def test_an_experiments_whole_output_is_kept_and_its_evidence_names_it():
    from agents.experimenter import append_evidence
    bus = Bus([])
    whole = "\n".join(f"n={i} ok" for i in range(2000))
    res = {"purpose": "test", "status": "ok", "text": "ok", "stdout": views.view(whole, "program", views.handle_of(whole)), "stdoutWhole": whole}
    ev = asyncio.run(append_evidence(bus, "c", res))
    out = next(e for e in bus.appended if e["type"] == "output")
    assert out["text"] == whole and ev["outputId"] == out["id"] and "stdoutWhole" not in ev and len(ev["stdout"]) < 4500


# ---- the Chair's Python over the page's records ----

def test_the_records_copy_reduces_ink_and_carries_no_secrets():
    from agents import records_copy
    events = [{"type": "stroke", "id": "s1", "seq": 1, "points": [[1, 2, .5], [9, 7, .5]]},
              {"type": "claim", "id": "c", "seq": 2, "prose": "p"}, {"type": "setting", "key": "model", "value": "m", "seq": 3}]
    files = records_copy.files(events, {"claims": []}, board="t", page="1")
    log = [json.loads(l) for l in files["log.jsonl"].decode().splitlines()]
    assert log[0] == {"type": "stroke", "id": "s1", "seq": 1, "ts": None, "author": None, "tool": None, "colour": None, "bbox": [1, 2, 9, 7]}
    assert json.loads(files["settings.json"]) == {"model": "m"} and b"prose" in files["log.jsonl"]
    assert not any(k in files["endpoints.json"].decode().lower() for k in ('"key', 'api_key', 'secret'))
    assert set(files) >= {"fold.json", "timeline.txt", "central.jsonl", "workspace.md", "prompts.py", "schemas.py"}


def test_page_python_runs_over_the_copy_and_is_off_without_a_sandbox_of_ones_own():
    from agents.chair import python_tool

    class Sandbox:
        def __init__(self):
            self.calls = []

        async def run(self, code, **kw):
            self.calls.append((code, kw))
            return {"exit": 0, "stdout": "3 claims\n", "stderr": ""}

    class B(Bus):
        board = "t"

        async def events(self):
            return [{"type": "claim", "id": "c", "seq": 1}]
    sb = Sandbox()
    tool = python_tool(B([]), sb)
    out = asyncio.run(tool.handler({"code": "print(3)"}))
    assert out.kind == "python" and out.text == "exit 0\n3 claims\n" and "log.jsonl" in sb.calls[0][1]["files"]
    asyncio.run(tool.handler({"code": "print(4)"}))
    assert sb.calls[1][1]["files"] is sb.calls[0][1]["files"]                   # the copy is made once per turn
    off = asyncio.run(python_tool(B([]), None).handler({"code": "print(1)"}))
    assert "off" in off and "do not leave" in off
    assert not tool.counted and tool.kind == "python"
