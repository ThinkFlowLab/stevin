"""Checks of sandbox/stevindraw, run by the sandbox venv's own Python (the server's venv has no numpy): tests/test_stevindraw.py
runs this file once and reports each check as a test. Prints one JSON object {check: null | "why it failed"}."""

import json
import math
import os
import sys
import tempfile
import traceback

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sandbox", "stevindraw"))

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

import stevindraw  # noqa: E402
import stevindraw_solid as js  # noqa: E402

CHECKS = {}


def check(f):
    CHECKS[f.__name__] = f
    return f


@check
def circumcircle_passes_through_the_vertices():
    a, b, c = (0, 0), (4, 0), (1.2, 2.6)
    o, r = stevindraw.circumcircle(a, b, c)
    assert all(abs(math.dist(o, p) - r) < 1e-9 for p in (a, b, c))
    o, r = stevindraw.incircle(a, b, c)
    assert r > 0 and 0 < o[1] < 2.6


@check
def colours_go_to_the_palette_and_white_leaves_no_ink():
    assert stevindraw.palette_of("graphite") == "graphite" and stevindraw.palette_of("black") == "graphite"
    assert stevindraw.palette_of("#d62728") == "red" and stevindraw.palette_of("C0") == "blue" and stevindraw.palette_of("tab:green") == "green"
    assert stevindraw.palette_of("white") is None and stevindraw.palette_of((1, 0, 0, 0)) is None
    assert stevindraw.palette_of("#fbe0d8") is None and stevindraw.palette_of("#fbe0d8", line=True) in ("red", "orange")   # a pale fill goes, a pale line stays
    assert stevindraw.palette_of("#f4c7b8") in ("red", "orange")


@check
def graphite_is_a_matplotlib_colour_and_comes_back_as_graphite_ink():
    fig, ax = plt.subplots()
    ax.plot([0, 1], [0, 1], color="graphite")                # failed with "'graphite' is not a valid value for color"
    d = stevindraw.capture(fig, "graphite", write=False)
    plt.close(fig)
    assert d.polylines and all(p["colour"] == "graphite" for p in d.polylines), {p["colour"] for p in d.polylines}


@check
def a_label_is_single_stroke_ink_with_greek_and_scripts():
    d = stevindraw.Drawing().label(r"$\pi(x) \le x^2_{n}$", (0, 0), 1.0)
    assert len(d.polylines) > 10
    w, hi, lo = stevindraw.text_extent("x^2", 1.0)
    assert hi > 1.0                                   # the superscript rises above a capital


@check
def a_drawing_writes_figure_json_moved_to_the_origin():
    d = stevindraw.Drawing().polygon([(1, 1), (5, 1), (3, 4)]).circle((3, 2), 0.5, "blue")
    fig = d.figure("A triangle")
    assert fig["caption"] == "A triangle" and fig["width"] == 4 and fig["height"] == 3
    pts = [p for pl in fig["polylines"] for p in pl["points"]]
    assert min(p[0] for p in pts) == 0 and min(p[1] for p in pts) == 0
    assert {pl["colour"] for pl in fig["polylines"]} == {"graphite", "blue"}


@check
def a_figure_needs_a_caption_and_a_finite_curve():
    for bad in (lambda: stevindraw.Drawing().line((0, 0), (1, 1)).figure(""),
                lambda: stevindraw.Drawing().line((0, 0), (1, float("nan")))):
        try:
            bad()
        except stevindraw.FigureError:
            continue
        raise AssertionError("accepted")


@check
def too_much_ink_is_refused_with_advice():
    x = np.linspace(0, 1, 3001)                       # 3000 strokes across the whole height: a band, not a curve
    d = stevindraw.Drawing().polyline(np.c_[x, np.arange(3001) % 2])
    try:
        d.figure("a zigzag")
    except stevindraw.FigureError as e:
        assert "oscillates" in str(e)
    else:
        raise AssertionError("accepted")


@check
def capture_keeps_lines_inside_the_axes_and_refuses_images():
    fig, ax = plt.subplots(figsize=(6, 4))
    x = np.linspace(-np.pi, np.pi, 3001)
    x = x[x != 0]
    ax.plot(x, np.sin(1 / x), color="C0")
    ax.set_ylim(-0.5, 0.5)                            # the curve leaves the axes: it must be clipped
    ax.set_title(r"$\sin(1/x)$")
    d = stevindraw.capture(fig, "sin(1/x)", write=False)
    ax_box = ax.get_window_extent()
    blue = [p for pl in d.polylines if pl["colour"] == "blue" for p in pl["points"]]
    assert blue and all(ax_box.y0 - 0.5 <= p[1] <= ax_box.y1 + 0.5 for p in blue)
    assert any(pl["colour"] == "graphite" for pl in d.polylines)       # axes, ticks, labels
    fig2, ax2 = plt.subplots()
    ax2.imshow(np.eye(3))
    try:
        stevindraw.capture(fig2, "an image", write=False)
    except stevindraw.FigureError as e:
        assert "contour" in str(e)
    else:
        raise AssertionError("an image was accepted")


@check
def capture_of_bars_and_contours_writes_a_figure():
    fig, ax = plt.subplots(figsize=(6, 4))
    ax.bar([1, 2, 3], [3, 5, 4], color="C0")
    ax.plot([0.5, 3.5], [2, 5], color="red")
    with tempfile.TemporaryDirectory() as tmp:
        out = stevindraw.capture(fig, "bars", path=os.path.join(tmp, "figure.json"))
        assert json.load(open(os.path.join(tmp, "figure.json")))["caption"] == "bars"
    closed = [pl for pl in out["polylines"] if pl["colour"] == "blue" and len(pl["points"]) >= 4]
    assert len(closed) >= 3                                               # three bars, as outlines
    fig, ax = plt.subplots(figsize=(5, 5))
    g = np.linspace(-2, 3, 80)
    X, Y = np.meshgrid(g, g)
    ax.contour(X, Y, np.exp(-X**2 - Y**2) - np.exp(-(X - 1)**2 - (Y - 1)**2), levels=8, cmap="RdBu")
    out = stevindraw.capture(fig, "contours", write=False).figure()
    assert {"red", "blue"} <= {pl["colour"] for pl in out["polylines"]}


@check
def a_solid_has_its_outline_its_edges_and_dashed_hidden_edges():
    r = js.render(js.Intersection(js.Cylinder("x"), js.Cylinder("y"), js.Cylinder("z")), js.Camera(35, 25), grid=160)
    solid = [pl for pl in r.drawing.polylines if not pl["dash"]]
    dashed = [pl for pl in r.drawing.polylines if pl["dash"]]
    assert len(solid) >= 4 and len(dashed) >= 2
    assert all(np.all(np.isfinite(pl["points"])) for pl in r.drawing.polylines)
    x0, y0, x1, y1 = r.drawing.bbox()
    assert 1.8 < x1 - x0 < 2.4 and 1.8 < y1 - y0 < 2.4        # it lies in the unit cube, seen at an angle


@check
def a_sphere_alone_is_a_circle_with_no_edges():
    r = js.render(js.Sphere(), js.Camera(20, 20), grid=160)
    assert len(r.drawing.polylines) == 1 and not r.drawing.polylines[0]["dash"]
    pts = r.drawing.polylines[0]["points"]
    rad = np.hypot(pts[:, 0], pts[:, 1])
    assert abs(rad.mean() - 1) < 0.02 and rad.std() < 0.02


@check
def a_curve_behind_a_solid_is_dashed():
    r = js.render(js.Sphere(), js.Camera(0, 0), grid=120)      # looking along -x
    r.curve([(-2, 0, 0), (-2, 0, 0.2)])                        # behind the sphere
    r.curve([(2, 0, 0), (2, 0, 0.2)])                          # in front
    assert r.drawing.polylines[-2]["dash"] and not r.drawing.polylines[-1]["dash"]


@check
def an_unbounded_scene_is_refused():
    try:
        js.render(js.Cylinder("z"), js.Camera(), grid=60)
    except stevindraw.FigureError as e:
        assert "unbounded" in str(e)
    else:
        raise AssertionError("accepted")


@check
def a_line_keeps_its_width_as_a_weight_and_a_grey_is_graphite_said_aloud():
    import contextlib
    import io
    fig, ax = plt.subplots(figsize=(4, 3))
    ax.axhline(0.5, color="0.85", lw=0.6)                       # a faint grid line, as a program means it
    ax.plot([0, 1], [0, 1], color="blue", lw=1.8)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        d = stevindraw.capture(fig, "weights", write=False)
    ws = {(p["colour"], p["weight"]) for p in d.polylines}
    assert ("graphite", 0.4) in ws and ("blue", 1.2) in ws, ws
    said = out.getvalue()
    assert "#d9d9d9 → graphite" in said and "#0000ff" not in said, said       # matplotlib's own "blue" is not a change


@check
def a_drawing_takes_a_weight_within_bounds_and_writes_it_only_when_not_one():
    d = stevindraw.Drawing().line((0, 0), (1, 1), weight=0.1).line((0, 1), (1, 0), weight=9).circle((0.5, 0.5), 0.2)
    fig = d.figure("weights")
    assert [p.get("weight") for p in fig["polylines"]] == [0.3, 3.0, None]
    try:
        stevindraw.Drawing().line((0, 0), (1, 1), weight=0)
    except stevindraw.FigureError as e:
        assert "weight" in str(e)
    else:
        raise AssertionError("a zero weight was accepted")



@check
def a_label_s_lines_carry_its_height_and_a_scaled_copy_scales_it():
    d = stevindraw.Drawing().label("x0", (0, 0), 2.0).line((0, 0), (10, 0))
    assert {p.get("text") for p in d.polylines} == {2.0, None}
    big = stevindraw.Drawing().add(d, scale=3)
    assert {p.get("text") for p in big.polylines} == {6.0, None}
    fig = d.figure("tagged")
    assert all(p.get("text") == 2.0 for p in fig["polylines"][:-1]) and "text" not in fig["polylines"][-1]


@check
def capture_tags_labels_with_their_height_and_markers_with_their_width():
    fig, ax = plt.subplots(figsize=(6.4, 4.4))
    ax.plot([0, 1, 2], [0, 1, 0], marker="o", markersize=4, color="blue", label="m=50")
    ax.set_xlabel("escape cutoff n", fontsize=10)
    ax.legend(fontsize=10)
    out = stevindraw.capture(fig, "tags", write=False).figure("tags")
    texts = sorted({p["text"] for p in out["polylines"] if "text" in p})
    marks = {p["marker"] for p in out["polylines"] if "marker" in p}
    assert texts and abs(texts[0] - 7.0) < 0.01, texts                   # 10 pt at 72 dpi: capitals 7 units high
    assert marks and all(3 <= m <= 5 for m in marks), marks              # markersize 4: about 4 units
    assert not any("marker" in p and "text" in p for p in out["polylines"])


@check
def a_small_label_in_a_large_figure_keeps_its_glyphs_curves():
    """Simplified at 1/1500 of the figure, a 0 of a 10 pt label lost most of its points."""
    d = stevindraw.Drawing().label("0", (0, 0), 7.0).line((0, 0), (900, 600))
    zero = max((p for p in d.figure("zero")["polylines"] if "text" in p), key=lambda p: len(p["points"]))
    assert len(zero["points"]) >= 15, len(zero["points"])

if __name__ == "__main__":
    out = {}
    for name, f in CHECKS.items():
        try:
            f()
            out[name] = None
        except Exception:  # noqa: BLE001
            out[name] = traceback.format_exc(limit=3)[-1500:]
        plt.close("all")
    print(json.dumps(out))
