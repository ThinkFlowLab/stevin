"""Plots and diagrams from the agents (agents/figure.py), against scripted models and the fake sandbox: a
figure program gets the stevindraw modules, its figure.json is checked, a failure is a fix turn, and the figure reaches the
page as one `figure` event the server places; the Genius draws through its tools, the Experimenter beside its evidence."""

import json

from aiohttp.test_utils import TestServer

from agents import experimenter, figure, genius
from agents.ledger import Ledger
from agents.llm import FakeLLM
from sandbox.client import SandboxClient
from server import figures
from server.store import fold, validate
from tests.fake_agents import FIGURE, fake_sandbox_app, figure_program, program

QUESTION = {"id": "cq", "short": "plot", "kind": "question", "prose": "Plot sin(1/x) from -π to π.", "symbols": {}, "strokeIds": ["s-1"]}


class Bus:
    """The page as the server keeps it: a figure is placed and its row written, as server/app.py does."""
    page = "1"

    def __init__(self):
        self.events = [{"type": "view", "id": "v", "x0": 0, "y0": 0, "x1": 1000, "y1": 800, "seq": 1},
                       {"type": "stroke", "id": "s-1", "seq": 2, "points": [[10, 10, 0.5, 0, 0, 0], [60, 20, 0.5, 0, 0, 16]]},
                       {"type": "claim", "seq": 3, **QUESTION}]

    async def state(self, strokes=False):
        return fold(self.events)

    async def state_of(self, page):
        return fold(self.events)

    async def pages(self):
        return ["1"]

    async def append(self, ev):
        ev = {"board": "t", "page": "1", "t0": 1, "seq": len(self.events) + 1, "author": "agents", **ev}
        assert validate(ev) is None, validate(ev)
        if ev["type"] == "figure":
            st = fold(self.events)
            placed = figures.placed(ev, self.events, st)
            assert not isinstance(placed, str), placed
            self.events.append(placed)
            self.events.append(dict(figures.row(placed, st, set()), seq=len(self.events) + 1))
            return ev
        self.events.append(ev)
        return ev

    def of(self, t):
        return [e for e in self.events if e["type"] == t]

    async def event(self, event_id):
        return next((e for e in self.events if e.get("id") == event_id), None)

    async def render(self, stroke_ids):
        self.rendered = list(stroke_ids)
        return b"\x89PNG"


async def sandbox():
    app = fake_sandbox_app()
    srv = TestServer(app)
    await srv.start_server()
    return srv, app, SandboxClient(f"http://127.0.0.1:{srv.port}")


async def test_a_figure_program_gets_stevindraw_and_its_figure_is_checked():
    srv, app, sb = await sandbox()
    try:
        llm = FakeLLM([{"tag": "experimenter.plot", "match": "", "reply": figure_program()}], Ledger())
        res = await figure.make_figure(llm, sb, "Plot sin(1/x) on [-π, π].", kind="plot")
        assert res["figure"]["caption"] == FIGURE["caption"] and res["turns"] == 1 and res["problem"] is None
        assert {"stevindraw.py", "stevindraw_solid.py", "stevindraw_font.py"} <= set(app["runs"][-1]["files"])
    finally:
        await srv.close()


async def test_no_figure_and_a_bad_figure_are_fix_turns():
    srv, app, sb = await sandbox()
    try:
        bad = dict(FIGURE, polylines=[{"colour": "purple", "points": [[0, 0], [1, 1]]}])
        llm = FakeLLM([{"tag": "genius.draw", "match": "", "reply": program({"status": "value"})},          # prints, draws nothing
                       {"tag": "genius.draw.fix", "match": "no figure.json", "reply": figure_program(bad), "once": True},
                       {"tag": "genius.draw.fix", "match": "cannot become ink", "reply": figure_program()}], Ledger())
        res = await figure.make_figure(llm, sb, "Draw a triangle.", kind="diagram", turns=3)
        assert res["figure"] is not None and res["turns"] == 3
        assert [c["tag"] for c in llm.calls] == ["genius.draw", "genius.draw.fix", "genius.draw.fix"]
        llm = FakeLLM([{"tag": "genius.draw", "match": "", "reply": "```sage\nplot(x)\n```"}], Ledger())
        res = await figure.make_figure(llm, sb, "Draw.", kind="diagram", turns=1)
        assert res["figure"] is None and "python" in res["problem"]
    finally:
        await srv.close()


async def test_the_genius_draws_through_its_tool_and_names_the_figure():
    srv, app, sb = await sandbox()
    try:
        bus, ledger = Bus(), Ledger()
        call = json.dumps({"tool": "experimenter.plot", "args": {"task": "sin(1/x) on [-π, π], sampled finely near 0"}})
        answer = json.dumps({"restated": "A plot of sin(1/x).", "outcome": "answered", "short": "Drawn as f1: it oscillates without limit near 0.",
                             "steps": [{"label": "derived", "text": "As x → 0, 1/x → ∞, so sin(1/x) takes every value in [-1, 1] on every interval (0, ε).", "hypotheses": []}],
                             "further": [], "testable": None})
        g = FakeLLM([{"tag": "genius", "match": "Drawn on the page as f1", "reply": answer},
                     {"tag": "genius", "match": "", "reply": call, "once": True}], ledger)
        exp = FakeLLM([{"tag": "experimenter.plot", "match": "", "reply": figure_program()}], ledger)
        v = FakeLLM([{"tag": "verifier.refute", "match": "", "reply": json.dumps({"restated_faithfully": True, "testable": False, "experiment": None, "suspect": []})},
                     {"tag": "verifier.steps", "match": "", "reply": json.dumps({"verdict": "pass", "objections": [], "resolved": []})}], ledger)
        tl = {"online": None, "sandbox": sb, "experimenter_llm": exp, "figure_kw": {"turns": 1, "wall_s": 5}}
        r = await genius.answer(bus, g, v, tl, QUESTION, [QUESTION], budget={"rounds": 1, "quick": False})
        (fig,) = bus.of("figure")
        assert fig["author"] == "experimenter" and fig["kind"] == "plot" and fig["replyId"] == r["id"] and fig["claimId"] == "cq"
        assert "polylines" not in fig and fig["strokes"]                 # placed by the server's rule
        st = fold(bus.events + [dict(r, seq=len(bus.events) + 1)])
        row = next(c for c in st["claims"] if c.get("figureId") == fig["id"])
        assert row["ref"] == "f1" and row["from"] == "cq" and row["marks"] == ["open"]
        q = next(c for c in st["claims"] if c["id"] == "cq")
        assert q["record"]["figures"][0]["ref"] == "f1"
        assert [t["tool"] for t in r["tools"]] == ["experimenter.plot"]
    finally:
        await srv.close()


async def test_the_experimenter_puts_its_own_plot_beside_the_evidence():
    srv, app, sb = await sandbox()
    try:
        bus = Bus()
        reply = program({"status": "no counterexample", "bound": "x ≤ 10^4", "checked": 10000}, marker="# FIGURE " + json.dumps(FIGURE))
        llm = FakeLLM([{"tag": "experimenter", "match": "", "reply": reply}], Ledger())
        claim = dict(QUESTION, kind="claim", prose="π(x) ≥ x/log x for x ≥ 17.")
        await experimenter.test(bus, llm, sb, claim, [claim], verb="test examples", budget={"turns": 1})
        (ev,) = bus.of("evidence")
        (fig,) = bus.of("figure")
        assert fig["evidenceId"] == ev["id"] and fig["author"] == "experimenter" and "requestId" not in fig
        assert {"stevindraw.py"} <= set(app["runs"][-1]["files"])
    finally:
        await srv.close()


def test_the_real_stevindraw_modules_are_what_the_sandbox_gets():
    files = figure.stevindraw_files()
    assert set(files) == {"stevindraw.py", "stevindraw_solid.py", "stevindraw_font.py", "jmdraw.py", "jmdraw_solid.py"}
    assert b"def capture(" in files["stevindraw.py"]


# Redraw: whoever drew a figure draws it again from the ink as it is now, beside the old one.

OLD_CODE = "import stevindraw\n# the old layout, legend over the data"


async def drawn(bus, *, author="genius", kind="diagram", task="a right triangle with its altitude"):
    """A figure on the bus's page, as a tool of the Genius leaves it; returns its row."""
    res = {"kind": kind, "figure": FIGURE, "code": OLD_CODE, "turns": 1, "model": "fake"}
    ref, why = await figure.put_on_page(bus, "cq", res, author=author, task=task)
    assert ref == "f1", why
    return next(c for c in (await bus.state())["claims"] if c.get("figureId"))


async def test_a_genius_diagram_is_redrawn_by_the_genius_from_its_ink_and_its_program():
    srv, app, sb = await sandbox()
    try:
        bus, ledger = Bus(), Ledger()
        row = await drawn(bus)
        assert "redraw" in row["buttons"]
        g = FakeLLM([{"tag": "genius.draw", "match": "", "reply": figure_program()}], ledger)
        exp = FakeLLM([], ledger)
        status = await figure.redraw(bus, row, llm_for={"genius": g, "experimenter": exp}.get, sandbox=sb, request_id="rq-1",
                                     figure_kw={"turns": 1, "wall_s": 5})
        assert status == "redrawn as f2" and exp.calls == []
        (call,) = g.calls
        assert call["image"] and OLD_CODE in call["last"] and "a right triangle with its altitude" in call["last"]
        assert set(bus.rendered) == set(row["strokeIds"])
        new = bus.of("figure")[-1]
        assert new["claimId"] == row["id"] and new["requestId"] == "rq-1" and new["redraw"] is True and new["author"] == "genius"
        assert new["task"] == "a right triangle with its altitude"          # the first instruction goes on to a later redraw
        st = fold(bus.events)
        f2 = next(c for c in st["claims"] if c.get("figureId") == new["id"])
        assert f2["ref"] == "f2" and f2["from"] == row["id"] and f2["redraw"] is True
        assert len([r for r in st["regions"] if r.get("figure")]) == 2         # the old ink stays beside it
        assert next(r for r in st["regions"] if r["lassoId"] == new["id"])["figure"]["redraw"] is True
        f1 = next(c for c in st["claims"] if c["id"] == row["id"])
        assert f1["record"]["figures"][0]["requestId"] == "rq-1"
    finally:
        await srv.close()


async def test_an_experimenter_plot_is_redrawn_by_the_experimenter():
    srv, app, sb = await sandbox()
    try:
        bus, ledger = Bus(), Ledger()
        row = await drawn(bus, author="experimenter", kind="plot", task="sin(1/x) on [-π, π]")
        g = FakeLLM([], ledger)
        exp = FakeLLM([{"tag": "experimenter.plot", "match": "", "reply": figure_program()}], ledger)
        status = await figure.redraw(bus, row, llm_for={"genius": g, "experimenter": exp}.get, sandbox=sb, figure_kw={"turns": 1, "wall_s": 5})
        assert status == "redrawn as f2" and g.calls == [] and [c["tag"] for c in exp.calls] == ["experimenter.plot"]
        new = bus.of("figure")[-1]
        assert new["author"] == "experimenter" and new["kind"] == "plot"
    finally:
        await srv.close()


async def test_a_figure_written_into_is_redrawn_with_the_pen_strokes_inside_it():
    bus = Bus()
    row = await drawn(bus)
    fig = bus.of("figure")[0]
    a = fig["at"]
    inside = [[a["x"] + a["w"] / 2 + d, a["y"] + a["h"] / 2, 0.5, 0, 0, 0] for d in (0, 5, 10)]
    outside = [[a["x"] + a["w"] + 300 + d, a["y"], 0.5, 0, 0, 0] for d in (0, 5, 10)]
    await bus.append({"type": "stroke", "id": "s-in", "points": inside})
    await bus.append({"type": "stroke", "id": "s-out", "points": outside})
    plan = figure.redraw_plan(row, fold(bus.events), fig)
    assert "s-in" in plan["strokeIds"] and "s-out" not in plan["strokeIds"] and "s-1" not in plan["strokeIds"]
    assert plan["author"] == "genius" and plan["code"] == OLD_CODE


def test_a_redraw_is_told_how_large_its_labels_came_out_on_the_page():
    """Told nothing, a model moves the legend about and keeps 10 pt labels: it guesses what to fix. The page's own
    measurement goes with the Redraw."""
    row = {"id": "cf", "figureId": "fg-1", "strokeIds": [], "prose": "a plot"}
    fig = {"id": "fg-1", "author": "experimenter", "kind": "plot", "caption": "radii", "task": "plot the radii",
           "at": {"x": 0, "y": 0, "w": 280.0, "h": 154.1, "scale": 0.58, "textPx": 4.1}}
    plan = figure.redraw_plan(row, {"claims": [row], "strokes": []}, fig)
    assert "smallest label came out 4.1 px high" in plan["description"] and "280 px wide" in plan["description"]
    assert "px high" not in figure.redraw_plan(row, {"claims": [row], "strokes": []}, {**fig, "at": {"x": 0, "y": 0, "w": 280.0, "h": 154.1, "scale": 0.58}})["description"]


async def test_a_sketch_in_the_mathematician_s_hand_is_redrawn_by_the_genius_from_its_reading():
    bus = Bus()
    sketch = {"type": "claim", "id": "cd", "short": "circles", "kind": "diagram", "author": "conjecturer", "strokeIds": ["s-1", "s-gone"],
              "prose": "Two concentric circles, the radius r marked.", "reading": "two circles and an arrow labelled r", "symbols": {}}
    await bus.append(sketch)
    st = fold(bus.events)
    cur = next(c for c in st["claims"] if c["id"] == "cd")
    assert figure.figure_of(cur, st) is None
    plan = figure.redraw_plan(cur, st, None)
    assert plan["strokeIds"] == ["s-1"] and plan["author"] == "genius" and plan["kind"] == "diagram" and plan["code"] is None
    assert "Two concentric circles" in plan["description"] and "arrow labelled r" in plan["description"]


async def test_a_figure_lassoed_again_with_the_mathematician_s_changes_keeps_its_program_and_its_author():
    bus = Bus()
    row = await drawn(bus, author="experimenter", kind="plot")
    await bus.append({"type": "claim", "id": "cl", "short": "edited-plot", "kind": "diagram", "author": "conjecturer", "symbols": {},
                      "strokeIds": row["strokeIds"] + ["s-1"], "prose": "The plot, with a point circled by hand."})
    st = fold(bus.events)
    cur = next(c for c in st["claims"] if c["id"] == "cl")
    fid = figure.figure_of(cur, st)
    assert fid == row["figureId"]
    plan = figure.redraw_plan(cur, st, await bus.event(fid))
    assert plan["author"] == "experimenter" and plan["kind"] == "plot" and plan["code"] == OLD_CODE
    assert "a point circled by hand" in plan["description"]


def test_redraw_is_worked_on_drawings_only_on_the_genius_lane_and_ends_in_a_figure_or_a_told():
    from agents.driver import lane_of, request_done
    from server.marks import worked
    assert worked({"kind": "diagram"}, "redraw") and not worked({"kind": "claim"}, "redraw")
    assert lane_of("redraw") == "genius"            # a second tap on a running redraw stops it (R-76)
    r = {"id": "rq-1", "verb": "redraw", "t0": 5}
    assert not request_done(r, {"figures": [{"requestId": None}]})
    assert request_done(r, {"figures": [{"requestId": "rq-1"}]})
    assert request_done(r, {"told": [{"requestId": "rq-1", "status": "no figure: …"}]})


async def test_a_redraw_tap_waits_in_the_small_print_until_its_figure_or_its_record_comes():
    bus = Bus()
    row = await drawn(bus)
    await bus.append({"type": "request", "id": "rq-9", "claimId": row["id"], "verb": "redraw"})
    f1 = lambda: next(c for c in fold(bus.events)["claims"] if c["id"] == row["id"])
    assert "redraw requested" in f1()["smallPrint"]
    await bus.append({"type": "told", "id": "td-9", "claimId": row["id"], "author": "driver", "lane": "genius", "verb": "redraw", "agent": "Genius",
                      "requestId": "rq-9", "status": "no figure: the program failed", "told": {"index": [], "definitions": [], "notes": [], "chars": 0}, "pulled": [], "calls": 1, "cost": 0.0, "seconds": 3.0, "prompt": ""})
    assert "redraw requested" not in f1()["smallPrint"]



async def test_a_note_on_the_figure_steers_its_redraw_and_the_image_is_said_to_win():
    srv, app, sb = await sandbox()
    try:
        bus, ledger = Bus(), Ledger()
        row = await drawn(bus, author="experimenter", kind="plot")
        await bus.append({"type": "claim", "id": "cn", "short": "legend-outside", "kind": "note", "author": "conjecturer", "symbols": {},
                          "strokeIds": ["s-1"], "prose": "f1: put the legend outside the axes and use fewer grid lines"})
        exp = FakeLLM([{"tag": "experimenter.plot", "match": "", "reply": figure_program()}], ledger)
        await figure.redraw(bus, row, llm_for={"experimenter": exp}.get, sandbox=sb, figure_kw={"turns": 1, "wall_s": 5})
        (call,) = exp.calls
        assert "legend outside the axes and use fewer grid lines" in call["last"]
        assert "the image is right" in call["last"]
    finally:
        await srv.close()


async def test_the_figure_s_name_is_read_after_its_row_arrives():
    class Late(Bus):
        """The server acknowledges the figure first and writes its row after (server/app.py)."""
        async def append(self, ev):
            out = await super().append(ev)
            if ev["type"] == "figure":
                self.held = self.events.pop()               # the row, not yet written
            return out

        async def wait_for(self, pred, timeout):
            self.events.append(self.held)
            return self.held if pred(self.held) else None

    bus = Late()
    res = {"kind": "plot", "figure": FIGURE, "code": OLD_CODE}
    ref, _ = await figure.put_on_page(bus, "cq", res, author="experimenter")
    assert ref == "f1"


async def test_redraw_says_why_where_the_model_reads_text_only():
    """Redraw reads the ink as an image; on a text-only model it says so and calls nothing."""
    bus, ledger = Bus(), Ledger()
    row = await drawn(bus)
    g = FakeLLM([], ledger)
    g.vision = False
    before = len(bus.events)
    status = await figure.redraw(bus, row, llm_for={"genius": g}.get, sandbox=object())
    assert status == figure.NO_REDRAW and g.calls == [] and len(bus.events) == before
    assert not hasattr(bus, "rendered")
