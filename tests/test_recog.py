import io

import pytest
from PIL import Image

from stevin_ink.group import classify, group, rejoin_splits, rows
from stevin_ink.prompts import EXPRESSION, PROMPTS, SAMPLING
from stevin_ink.render import enclosed, point_in_polygon, render, width_for


def stroke(sid, x0, y0, x1, y1, t0=0, n=10, pointer=1, author="a", p=0.5):
    pts = [[x0 + (x1 - x0) * k / (n - 1), y0 + (y1 - y0) * k / (n - 1), p, 0, 0, 16 * k] for k in range(n)]
    return {"type": "stroke", "id": sid, "t0": t0, "pointerId": pointer, "author": author, "points": pts}


def wave(sid, x0, y0, w, h, t0=0, n=12):
    """A stroke that fills a w×h box, so its bbox height is h."""
    pts = [[x0 + w * k / (n - 1), y0 + (h if k % 2 else 0), 0.5, 0, 0, 16 * k] for k in range(n)]
    return {"type": "stroke", "id": sid, "t0": t0, "pointerId": 1, "author": "a", "points": pts}


def two_rows():
    return [wave("a1", 0, 0, 30, 20, 0), wave("a2", 40, 2, 30, 18, 500), wave("a3", 80, 0, 30, 20, 1000),
            wave("b1", 0, 40, 30, 20, 3000), wave("b2", 40, 41, 30, 19, 3500), wave("b3", 80, 40, 30, 20, 4000)]


def test_two_rows_in_reading_order():
    g = group(two_rows())
    assert len(g.rows) == 2
    assert g.rows[0].ids == ["a1", "a2", "a3"] and g.rows[1].ids == ["b1", "b2", "b3"]
    assert g.kind == "group"
    assert g.ids == ["a1", "a2", "a3", "b1", "b2", "b3"]


def test_one_row_is_expression_and_override_wins():
    g = group(two_rows(), ids=["a3", "a1", "a2"])
    assert g.kind == "expression" and g.ids == ["a1", "a2", "a3"]
    assert group(two_rows(), ids=["a1"], kind="diagram").kind == "diagram"
    with pytest.raises(ValueError):
        group(two_rows(), kind="scribble")


def test_small_marks_join_nearest_row():
    s = two_rows() + [stroke("dot", 35, 10, 36, 11, t0=1200)]   # an i-dot sized mark near row a
    rs = rows(rejoin_splits(s))
    assert len(rs) == 2 and "dot" in rs[0].ids


def test_split_strokes_rejoin():
    a = stroke("s1", 0, 0, 100, 0, t0=1000, n=5)                 # ends at (100, 0) at t0 + 64
    b = stroke("s2", 100, 0, 200, 30, t0=1000 + 64 + 10, n=5)     # continues within 50 ms at the same point
    c = stroke("s3", 300, 0, 400, 0, t0=5000, n=5)
    units = rejoin_splits([b, c, a])
    assert [u.ids for u in units] == [["s1", "s2"], ["s3"]]
    assert units[0].bbox == (0, 0, 200, 30)


def test_diagram_heuristic():
    circle = {"type": "stroke", "id": "c", "t0": 0, "pointerId": 1, "author": "a",
              "points": [[100 + 80 * __import__("math").cos(t / 10), 100 + 80 * __import__("math").sin(t / 10), 0.5, 0, 0, t] for t in range(0, 63)]}
    labels = [stroke("l1", 60, 90, 70, 100, t0=2000), stroke("l2", 130, 90, 140, 100, t0=2500)]
    assert group([circle] + labels).kind == "diagram"
    assert classify([], [], None) == "group"


def test_render_png_and_transform():
    png, tf = render(two_rows())
    img = Image.open(io.BytesIO(png))
    assert img.format == "PNG" and img.width <= 2048 and 1.0 <= tf["scale"] <= 4.0
    assert (img.width, img.height) == (tf["width"], tf["height"])
    dark = sum(1 for px in img.convert("L").tobytes() if px < 128)
    assert dark > 100
    # page point (0, 0) is the top-left stroke start; it maps inside the padded image
    px, py = (0 - tf["x0"]) * tf["scale"], (0 - tf["y0"]) * tf["scale"]
    assert 0 < px < img.width and 0 < py < img.height
    assert width_for(1.0) == 6.0 and abs(width_for(0.0) - 2.4) < 1e-9


def test_polygon_and_enclosed():
    poly = [[-5, -5], [120, -5], [120, 30], [-5, 30]]
    assert point_in_polygon(10, 10, poly) and not point_in_polygon(200, 10, poly)
    ids = [s["id"] for s in enclosed(two_rows(), poly)]
    assert ids == ["a1", "a2", "a3"]


def test_prompts():
    assert EXPRESSION == ("I have an image of a handwritten mathematical expression. "
                          "Please write out the expression of the formula in the image using LaTeX format.")
    assert set(PROMPTS) == set(SAMPLING) == {"expression", "group", "diagram", "unified"}
    assert "do not correct" in PROMPTS["group"] and "Do not interpret" in PROMPTS["diagram"]


def test_superscript_does_not_split_a_line():
    # A: a superscript-sized unit at the top; C: the line body; B: a unit inside the body. Sorted by
    # y-centre the order is A, C, B: A opens a row, C overlaps it too little for the first pass, B joins
    # C. The second pass merges A into the line (measured on the Figure 1 page).
    a = wave("sup", 30, 0, 6, 14, 0)
    c = wave("body", 0, 10, 100, 50, 100)
    b = wave("mid", 40, 30, 20, 30, 200)
    rs = rows(rejoin_splits([a, b, c]))
    assert len(rs) == 1 and set(rs[0].ids) == {"sup", "body", "mid"}
    # neighbouring lines overlapping by less than a quarter stay separate
    d = wave("next", 0, 57, 100, 50, 300)      # overlaps the body's 10..60 by 3 px of 50
    assert len(rows(rejoin_splits([a, b, c, d]))) == 2


# ---- the unified prompt and the bench ----

def test_unified_split_keeps_writing_and_drawing_apart():
    from stevin_ink.prompts import split as _split
    r = _split("unified", "Let $x$ be random\nDiagram: a circle with 1/3 and 2/3 marked\nn/3 sum-free")
    assert r["text"] == "Let $x$ be random\nn/3 sum-free"
    assert r["description"] == "Diagram: a circle with 1/3 and 2/3 marked"
    assert r["latex"] == "Let $x$ be random"
    plain = _split("unified", "one line")
    assert plain["description"] is None and plain["text"] == "one line"


def test_unified_prompt_forbids_correction_and_asks_for_both_halves():
    u = PROMPTS["unified"]
    assert "do not correct" in u and "Diagram:" in u and "must produce both" in u
    assert SAMPLING["unified"]["temperature"] == 0.0


def test_bench_routes_and_selections():
    from recog.bench import endpoint_for, routes_from, selections
    cfg = {"recogniser": {"url": "u", "model": "qwen", "prompt": "unified"},
           "bench": {"big": {"url": "v", "model": "flash", "prompt": "unified"}, "same": {"url": "v", "model": "flash"}}}
    cur, big, same = routes_from(cfg, ["current", "big", "same"])
    assert endpoint_for(cur, "diagram") == (cfg["recogniser"], "unified")       # one endpoint, one prompt, any ink
    assert endpoint_for(big, "diagram") == (cfg["bench"]["big"], "unified")     # the route's prompt wins
    assert endpoint_for(same, "diagram")[1] == "diagram"                        # without one, the kind decides
    with pytest.raises(SystemExit):
        routes_from({"bench": {}}, ["current"])
    with pytest.raises(SystemExit):
        routes_from(cfg, ["nope"])
    with pytest.raises(SystemExit):
        routes_from({"bench": {"x": {"prompt": "scribble"}}}, ["x"])

    events = [{"type": "recognition", "id": "r-1", "strokeIds": ["a", "b"], "kind": "expression"},
              {"type": "recognition", "id": "r-2", "strokeIds": ["c"], "kind": "diagram"},
              {"type": "recognition", "id": "r-3", "strokeIds": ["b", "a"], "kind": "group"},   # same ink as r-1
              {"type": "recognition", "id": "r-4", "strokeIds": ["gone"], "kind": "group"}]
    present = {"a": {}, "b": {}, "c": {}}
    sels = selections(events, present, "recognition")
    assert [s["from"] for s in sels] == ["r-3", "r-2"]                          # deduped by ink, erased ink dropped
    assert [s["from"] for s in selections(events, present, "recognition", only=["r-2"])] == ["r-2"]
    mixed = selections(events, present, "recognition", union=["r-3", "r-2"])
    assert mixed[-1]["from"] == "r-3+r-2" and sorted(mixed[-1]["strokeIds"]) == ["a", "b", "c"]
    with pytest.raises(SystemExit):
        selections(events, present, "recognition", union=["r-9"])


async def test_a_refused_connection_is_unreachable_not_just_an_error():
    import socket

    from recog.client import recognise
    with socket.socket() as s:                   # a port nothing listens on
        s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    r = await recognise("unified", b"png", {"url": f"http://127.0.0.1:{port}/v1", "model": "m", "timeout_s": 2})
    assert r.get("unreachable") and "ClientConnectorError" in r["error"]
