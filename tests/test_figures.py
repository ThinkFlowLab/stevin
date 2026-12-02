"""A figure an agent drew becomes ink (server/figures.py): checked, placed in an empty part of the last view,
cut into short strokes, a region and a `diagram` row of its own; the fold treats its strokes as any other ink."""

import math

import pytest

from server import figures
from server.app import make_app
from server.store import fold, validate
from conftest import as_driver


def fig(**kw):
    ev = {"type": "figure", "id": "fg-1", "board": "t", "page": "1", "author": "genius", "t0": 5000, "claimId": "c-q",
          "kind": "diagram", "caption": "A triangle and its circumcircle", "width": 4.0, "height": 2.0,
          "polylines": [{"colour": "graphite", "dash": False, "points": [[0, 0], [4, 0], [2, 2], [0, 0]]},
                        {"colour": "blue", "dash": True, "points": [[0, 1], [4, 1]]}]}
    ev.update(kw)
    return ev


def stroke(i, x0, y0, x1, y1):
    return {"type": "stroke", "id": f"s-{i}", "board": "t", "page": "1", "author": "author1", "t0": 1000 + i, "tool": "pen",
            "colour": "graphite", "points": [[x0, y0, 0.5, 0, 0, 0], [x1, y1, 0.5, 0, 0, 16]]}


def view(x0=0, y0=0, x1=1000, y1=800):
    return {"type": "view", "id": "v-1", "board": "t", "page": "1", "author": "author1", "t0": 900, "x0": x0, "y0": y0, "x1": x1, "y1": y1}


def placed(events, ev=None):
    ev = ev or fig()
    out = figures.placed(ev, events, fold(events))
    assert not isinstance(out, str), out
    return out


# ---- check ----

@pytest.mark.parametrize("bad, why", [
    ({"kind": "picture"}, "kind"),
    ({"caption": " "}, "caption"),
    ({"width": 0}, "width"),
    ({"polylines": []}, "polylines"),
    ({"polylines": [{"colour": "purple", "points": [[0, 0], [1, 1]]}]}, "colour"),
    ({"polylines": [{"colour": "red", "points": [[0, 0]]}]}, "two points"),
    ({"polylines": [{"colour": "red", "points": [[0, 0], [1, float("nan")]]}]}, "finite"),
    ({"polylines": [{"colour": "red", "weight": 5, "points": [[0, 0], [1, 1]]}]}, "weight"),
])
def test_a_figure_that_cannot_be_ink_is_refused(bad, why):
    assert why in figures.check(fig(**bad))


def test_the_point_cap_holds():
    many = [{"colour": "red", "points": [[i, 0], [i, 1]]} for i in range(30)]
    assert "points" in figures.check(fig(polylines=many), {**figures.DEFAULTS, "max_points": 50})


def test_both_forms_of_the_event_validate_and_a_mark_is_refused():
    assert validate(fig()) is None
    assert validate(placed([view()])) is None
    assert "mark" in validate(fig(marks=["proved"]))
    assert "claimId" in validate(fig(claimId=None))
    assert "view" in validate(view(x1=-5))


# ---- place ----

def test_an_empty_view_takes_the_figure_at_its_centre():
    out = placed([view()])
    a = out["at"]
    assert a["w"] == pytest.approx(450)                 # 45 % of a 1000 px wide view
    assert a["x"] + a["w"] / 2 == pytest.approx(500, abs=20)
    assert a["y"] + a["h"] / 2 == pytest.approx(400, abs=20)


def test_an_occupied_centre_sends_the_figure_down_the_page():
    evs = [view(), stroke(1, 300, 350, 700, 450)]       # a line of writing across the centre
    a = placed(evs)["at"]
    assert a["y"] >= 450 + figures.MARGIN_PX             # below the writing, not above it


def test_a_full_view_puts_the_figure_below_the_lowest_ink():
    evs = [view()] + [stroke(i, 0, 10 + 60 * i, 1000, 10 + 60 * i) for i in range(14)]
    a = placed(evs)["at"]
    assert a["y"] > 10 + 60 * 13


def test_without_a_view_the_figure_goes_near_the_ink():
    a = placed([stroke(1, 2000, 3000, 2100, 3010)])["at"]
    assert 1900 < a["x"] < 3300 and a["y"] > 2900


def test_a_tall_figure_fits_the_view_height():
    a = placed([view()], fig(width=1, height=10, polylines=[{"colour": "red", "points": [[0, 0], [1, 10]]}]))["at"]
    assert a["h"] <= 0.8 * 800 + 1


# ---- cut ----

def test_every_stroke_is_short_and_the_line_is_unbroken():
    out = placed([view()])
    solid = [s for s in out["strokes"] if s["colour"] == "graphite"]
    for s in out["strokes"]:
        length = sum(math.dist(p, q) for p, q in zip(s["points"], s["points"][1:]))
        assert length <= figures.SEG_PX + 0.2               # the points are rounded to 0.1 px
    assert all(a["points"][-1] == b["points"][0] for a, b in zip(solid, solid[1:]))      # the triangle's pieces meet
    perimeter = sum(math.dist(p, q) for s in solid for p, q in zip(s["points"], s["points"][1:]))
    assert perimeter == pytest.approx(450 * (1 + 2 * math.sqrt(2) / 2), rel=0.01)


def test_a_dashed_line_is_dashes_with_gaps():
    out = placed([view()])
    dashes = [s for s in out["strokes"] if s["colour"] == "blue"]
    assert len(dashes) == pytest.approx(450 / (figures.DASH_PX + figures.GAP_PX), abs=2)
    gaps = [math.dist(a["points"][-1], b["points"][0]) for a, b in zip(dashes, dashes[1:])]
    assert all(g == pytest.approx(figures.GAP_PX, abs=0.2) for g in gaps)


def test_too_much_ink_is_refused_with_advice():
    wiggle = [{"colour": "blue", "points": [[i / 1000, (i % 2)] for i in range(12000)]}]
    why = figures.placed(fig(width=12, height=1, polylines=wiggle), [view()], fold([view()]))
    assert isinstance(why, str) and "strokes" in why


# ---- the fold ----

def logged(events, ev):
    out = placed(events, ev)
    row = figures.row(out, fold(events), set())
    return events + [dict(out, seq=len(events) + 1), dict(row, seq=len(events) + 2)]


def test_a_figure_is_ink_a_done_region_and_a_diagram_row():
    evs = logged([view()], fig())
    st = fold(evs)
    ids = [s["id"] for s in st["strokes"]]
    assert ids and all(i.startswith("fg-1.") for i in ids)
    assert {s["colour"] for s in st["strokes"]} == {"graphite", "blue"}
    (reg,) = st["regions"]
    assert reg["lassoId"] == "fg-1" and reg["state"] == "done" and reg["figure"]["claimId"] == "c-q"
    (row,) = st["claims"]
    assert row["kind"] == "diagram" and row["ref"] == "f1" and row["from"] == "c-q" and row["marks"] == ["open"]
    assert row["smallPrint"] == "drawn by the Genius · ink"
    assert reg["claimIds"] == [row["id"]]


def test_erasing_a_few_strokes_leaves_the_rest():
    evs = logged([view()], fig())
    first = [s["id"] for s in fold(evs)["strokes"]][:3]
    st = fold(evs + [{"type": "erase", "id": "e-1", "strokeIds": first, "seq": 99}])
    assert not set(first) & {s["id"] for s in st["strokes"]}
    assert len(st["regions"]) == 1 and len(st["claims"]) == 1


def test_forgetting_the_source_row_keeps_the_figure():
    q = {"type": "claim", "id": "c-q", "strokeIds": ["s-1"], "short": "q", "prose": "Draw a triangle", "kind": "question", "seq": 2}
    evs = logged([view(), stroke(1, 0, 0, 10, 10), q], fig())
    st = fold(evs + [{"type": "forget", "id": "fo-1", "claimId": "c-q", "seq": 99}])
    assert [c["kind"] for c in st["claims"]] == ["diagram"] and len(st["regions"]) == 1
    before = fold(evs)
    src = next(c for c in before["claims"] if c["id"] == "c-q")
    assert src["record"]["figures"][0]["ref"] == "f1"


def test_forgetting_the_figure_row_takes_the_region_and_leaves_the_ink():
    evs = logged([view()], fig())
    row = fold(evs)["claims"][0]
    st = fold(evs + [{"type": "forget", "id": "fo-1", "claimId": row["id"], "seq": 99}])
    assert st["claims"] == [] and st["regions"] == [] and st["strokes"]


def test_a_figure_moves_with_its_region():
    evs = logged([view()], fig())
    st = fold(evs)
    ids = [s["id"] for s in st["strokes"]]
    x = st["strokes"][0]["points"][0][0]
    moved = fold(evs + [{"type": "move", "id": "m-1", "lassoId": "fg-1", "strokeIds": ids, "dx": 30, "dy": 0, "seq": 99}])
    assert moved["strokes"][0]["points"][0][0] == pytest.approx(x + 30)
    assert moved["regions"][0]["polygon"][0][0] == pytest.approx(st["regions"][0]["polygon"][0][0] + 30)


def test_writing_into_the_figure_makes_its_region_stale():
    evs = logged([view()], fig())
    a = fold(evs)["regions"][0]["polygon"]
    mid = ((a[0][0] + a[2][0]) / 2, (a[0][1] + a[2][1]) / 2)
    st = fold(evs + [dict(stroke(9, mid[0], mid[1], mid[0] + 5, mid[1] + 5), seq=99)])
    assert st["regions"][0]["state"] == "stale"


# ---- through the socket ----

@pytest.fixture
def app(tmp_path):
    return make_app(pages_root=tmp_path)


async def test_an_agents_figure_is_placed_by_the_server_and_its_row_written(aiohttp_client, app):
    client = await aiohttp_client(app)
    page = await client.ws_connect("/ws?board=t&page=1")
    agent = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    await page.receive_json(); await agent.receive_json()
    await page.send_json(view())
    while (await page.receive_json())["type"] != "ack":
        pass
    await agent.send_json(fig())
    while (m := await agent.receive_json())["type"] != "ack":
        assert m["type"] != "error", m
    got = []
    while len([m for m in got if m["type"] in ("figure", "claim")]) < 2:
        got.append(await page.receive_json())
    f = next(m for m in got if m["type"] == "figure")
    assert "polylines" not in f and f["strokes"] and f["at"]["w"] == pytest.approx(450)
    c = next(m for m in got if m["type"] == "claim")
    assert c["author"] == "server" and c["figureId"] == "fg-1" and c["kind"] == "diagram"
    st = await (await client.get("/api/pages/t/1")).json()
    assert st["claims"][0]["ref"] == "f1" and st["regions"][0]["lassoId"] == "fg-1"
    await agent.send_json(fig(id="fg-2", polylines=[{"colour": "purple", "points": [[0, 0], [1, 1]]}]))
    while (m := await agent.receive_json())["type"] not in ("ack", "error"):
        pass
    assert m["type"] == "error" and "colour" in m["reason"]
    await page.close(); await agent.close()


def test_a_line_s_weight_goes_to_every_piece_and_to_its_strokes():
    ev = fig(polylines=[{"colour": "graphite", "weight": 0.4, "points": [[0, 0], [4, 0]]},
                        {"colour": "blue", "points": [[0, 1], [4, 1]]}])
    out = placed([view()], ev)
    thin = [s for s in out["strokes"] if s["colour"] == "graphite"]
    assert thin and all(s["weight"] == 0.4 for s in thin)
    assert all("weight" not in s for s in out["strokes"] if s["colour"] == "blue")      # an ordinary line says nothing
    assert validate(dict(out, seq=1)) is None
    sts = figures.stroke_events(out)
    assert {s.get("weight") for s in sts} == {0.4, None}
    assert validate(dict(out, strokes=[dict(out["strokes"][0], weight=7)])) is not None


def test_the_recogniser_s_image_draws_a_figure_s_lines_as_thick_as_the_page():
    import io

    from PIL import Image

    from stevin_ink.render import render

    def ink(weight):
        st = {"id": "fg.0", "width": "fine", "weight": weight, "points": [[0, 0, 0.5, 0, 0, 0], [200, 0, 0.5, 0, 0, 0]]}
        png, _ = render([st], row_height=48)
        im = Image.open(io.BytesIO(png)).convert("L")
        return sum(1 for v in im.tobytes() if v < 128)
    assert ink(0.4) < ink(1) < ink(2)


# ---- small details (10 pt labels come out 4 to 6 px high, in 2.2 px lines) ----

def labelled(text=7.0, marker=None, width=460.0, height=320.0):
    """A matplotlib figure as stevindraw captures it at 72 dpi: 6.4 by 4.4 inches, its labels 10 pt (7 units high)."""
    pls = [{"colour": "graphite", "dash": False, "points": [[0, 0], [width, 0], [width, height]]},
           {"colour": "graphite", "dash": False, "text": text, "points": [[10, 10], [13, 17], [16, 10]]},
           {"colour": "graphite", "dash": False, "text": 2 * text, "points": [[100, 300], [110, 314]]}]
    if marker:
        pls.append({"colour": "blue", "dash": False, "marker": marker, "points": [[50, 50], [53, 50], [53, 53], [50, 53], [50, 50]]})
    return fig(width=width, height=height, polylines=pls)


def test_the_smallest_label_is_twelve_px_high_on_the_page_and_the_figure_grows_for_it():
    """At 45 % of a 610 px view f2 was 280 px wide; its labels now decide: 12 px, the figure about 790 px wide."""
    out = placed([view(0, 0, 610, 520)], labelled())
    a = out["at"]
    assert a["textPx"] == pytest.approx(12, abs=0.05) and a["w"] == pytest.approx(460 * 12 / 7, abs=1)
    big = placed([view(0, 0, 3000, 2000)], labelled())["at"]           # a view wide enough already: 45 % of it, as before
    assert big["w"] == pytest.approx(900, abs=1) and big["textPx"] > 12


def test_a_label_s_line_is_as_thick_as_typed_text_of_its_height():
    from server import typed
    out = placed([view(0, 0, 610, 520)], labelled())
    s = out["at"]["scale"]
    label = fig(polylines=[p for p in labelled()["polylines"] if p.get("text") == 7.0], height=320.0)
    weights = {st.get("weight", 1) for st in figures.cut(label, 0, 0, s)}
    assert weights == {typed.weight_of(12)} == {0.6}                       # 1.3 px for a 12 px letter: nine lines high
    assert figures.line_weight({"weight": 1, "text": 14}, s) == pytest.approx(14 * s / 20, abs=0.01)
    assert figures.line_weight({"weight": 1.4}, s) == 1.4                  # an ordinary line keeps its own


def test_a_marker_is_drawn_thin_enough_to_keep_its_shape():
    out = placed([view(0, 0, 610, 520)], labelled(marker=3.0))
    s = out["at"]["scale"]
    (w,) = {st.get("weight", 1) for st in figures.cut(labelled(marker=3.0), 0, 0, s) if st["colour"] == "blue"}
    assert w * figures.FIGURE_LINE_PX * figures.MARK_LINES <= 3.0 * s + 0.05


def test_labels_too_small_for_the_largest_figure_are_refused_with_the_numbers():
    why = figures.check(labelled(text=4.0, width=600))
    assert why and "smallest label is 4 high" in why and "6.0 px" in why and "at least 12" in why and "1/75" in why
    assert "figsize" in why and "font.size" in why
    assert figures.check(labelled(marker=1.0)) is None                     # a small marker is drawn thinner, never refused
    assert figures.check(labelled(text=-1)) and "positive" in figures.check(labelled(text=-1))


def test_a_figure_without_labels_is_placed_as_before():
    assert "textPx" not in placed([view()])["at"] and placed([view()])["at"]["w"] == pytest.approx(450)


def test_no_piece_starts_with_a_repeated_point():
    """A cut 0.04 px from a corner left two points equal once rounded at a piece's start, drawn as a blob on the page."""
    o = [[300.5, 7.0], [299.9, 6.7], [299.2, 6.0], [298.9, 5.0], [298.9, 4.3], [299.2, 3.3], [299.9, 2.7], [300.5, 2.3], [301.5, 2.3],
         [302.2, 2.7], [302.9, 3.3], [303.2, 4.3], [303.2, 5.0], [302.9, 6.0], [302.2, 6.7], [301.5, 7.0], [300.5, 7.0]]
    pieces = figures.cut({"height": 305.0, "polylines": [{"colour": "graphite", "text": 7.0, "points": o}]}, 0, 0, 1.714)
    assert len(pieces) == 3 and all(a != b for st in pieces for a, b in zip(st["points"], st["points"][1:]))


def test_no_piece_keeps_a_segment_shorter_than_half_a_px_and_the_pieces_still_meet():
    """A piece of a 0 ending [310.0, 112.4], [309.9, 112.4], 0.1 px at the glyph's top turn, would give the outline the
    stroke's end direction and draw a blob."""
    zero = [[307.2, 111.9], [305.5, 112.4], [304.3, 114.1], [303.8, 117.1], [303.8, 118.8], [304.3, 121.6], [305.5, 123.3],
            [307.2, 123.9], [308.3, 123.9], [310.0, 123.3], [311.1, 121.6], [311.7, 118.8], [311.7, 117.1], [311.1, 114.1],
            [310.0, 112.4], [308.3, 111.9], [307.2, 111.9]]
    for s in (1.0, 1.0004, 1.37, 1.5584, 2.0):
        pieces = figures.cut({"height": 130.0, "polylines": [{"colour": "graphite", "text": 9.0, "points": zero}]}, 0.03, 0.07, s)
        assert all(math.dist(a, b) >= figures.MIN_SEG_PX for st in pieces for a, b in zip(st["points"], st["points"][1:])), s
        assert all(a["points"][-1] == b["points"][0] for a, b in zip(pieces, pieces[1:])), s
        # and no piece under 3 px: perfect-freehand drops every point within 3 px of a stroke's end (the blob's cause)
        lengths = [sum(math.dist(a, b) for a, b in zip(st["points"], st["points"][1:])) for st in pieces]
        assert min(lengths) >= figures.SEG_PX / 2 - 0.2 and max(lengths) <= figures.SEG_PX + 0.2, (s, lengths)


def test_a_large_label_s_curves_are_rounded_and_its_corners_kept(monkeypatch):
    circle = [(math.cos(t) * 20, math.sin(t) * 20) for t in [i * 2 * math.pi / 12 for i in range(13)]]
    round_ = figures.rounded(circle)
    assert len(round_) > 3 * len(circle) and round_[0] == circle[0] and round_[-1] == circle[-1]
    def sharpest(pts):                         # the largest turn between two pieces, in degrees: 30 for the 12-gon
        turns = []
        for a, b, c in zip(pts, pts[1:], pts[2:]):
            u, v = (b[0] - a[0], b[1] - a[1]), (c[0] - b[0], c[1] - b[1])
            turns.append(math.degrees(abs(math.atan2(u[0] * v[1] - u[1] * v[0], u[0] * v[0] + u[1] * v[1]))))
        return max(turns)
    assert sharpest(round_) < sharpest(circle) / 3
    vee = [(0, 20), (5, 10), (10, 0), (15, 10), (20, 20)]                  # a v: its bottom is a corner
    assert (10, 0) in figures.rounded(vee)
    label = {"height": 1.0, "polylines": [{"colour": "graphite", "text": 1.0, "points": circle}]}
    small, large = figures.cut(label, 0, 0, 12), figures.cut(label, 0, 0, 24)
    monkeypatch.setattr(figures, "ROUND_TEXT_PX", 1e9)                    # as the font drew it
    assert small == figures.cut(label, 0, 0, 12), "a 12 px label is not rounded"
    def joined(sts):                           # the pieces end to end, each joint once
        pts = [tuple(q) for st in sts for q in st["points"]]
        return [q for i, q in enumerate(pts) if i == 0 or q != pts[i - 1]]
    assert sharpest(joined(large)) < sharpest(joined(figures.cut(label, 0, 0, 24))) / 2, "a 24 px label is rounded"


def test_the_figure_rules_state_the_page_s_own_limits():
    """The rules a figure's program is given name the limits the server holds a figure to (`figures.DEFAULTS`): both
    sides of the page's box, and the smallest label as a fraction of the larger side, which is what `max_scale` bounds."""
    from agents.prompts import FIGURE_RULES
    from server import figures
    d = figures.DEFAULTS
    assert f"at most {d['max_width_px']} px wide and {d['max_height_px']} px high" in FIGURE_RULES
    assert d["max_width_px"] == d["max_height_px"]
    assert f"1/{d['max_width_px'] // d['min_text_px']} of the figure's larger side" in FIGURE_RULES
    assert f"at least {d['min_text_px']} px high" in FIGURE_RULES


def test_a_tall_figure_s_refusal_names_its_label_against_its_height():
    """The page's box is square, so a tall figure is scaled by its height: the refusal gives the label's ratio to the
    larger side, as the figure's rules state the limit."""
    why = figures.check(labelled(text=4.0, width=300, height=600))
    assert why and "1/150 of the figure's larger side" in why and "1/75 of the figure's larger side" in why
    assert "1/75 of the figure's width" not in why and "of the width" not in why
