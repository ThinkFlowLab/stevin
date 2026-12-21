"""Typeset objects on the sheet (the text tool and a copied formula: doc/spec/2-page/typed-text-and-keys.md, R-99).

The client lays the source out with MathJax (client/typeset.js) and sends `{type: "typeset", id, x, y, size, colour,
source, engine, outline: {w, h, paths: [[d, a, b, c, d, e, f], …]}}`: the object's top left corner in page px, a
capital's height, the pen's colour, what was typed, and the outline, each path in SVG's path syntax with the matrix
that puts it in page px from the corner. The server checks the outline's shape, computes the box and logs it; it never
lays the source out again, so that no later change of MathJax or its font moves an object.

The fold makes the object one stroke of the sheet (`stroke_of`) whose points are its box's corners, so that a lasso
takes it whole, a move moves it and the bar recolours it. The eraser takes what it touches by a mask: a `mask` event
`{target, points, width}` is a stroke of the eraser over the object, kept on it (`masks`), moved with it, and erased
or restored by its id like a stroke, so that undo works on it as on ink. An object with no mask is intact: a lasso of
intact objects reads their sources without a model (R-101); one erased in part is read as an image.

The renderers that are not a browser draw the outline as polygons (`render_strokes`), its masks cleared, through the
`fill` and `clear` of stevin_ink.render."""

from __future__ import annotations

import math
import re

from server import typed

SOURCE_MAX = typed.SOURCE_MAX
SIZE_MIN, SIZE_MAX = typed.SIZE_MIN, typed.SIZE_MAX
EXTENT_MAX = 20000.0                      # page px, an outline's width or height
PATHS_MAX = 20000                         # paths in one outline (a full source of glyphs and rules)
D_MAX = 20_000                            # characters of path data in one path: a glyph of NewCM takes at most about 1 500
# Characters of path data per character of the source, and for the first: MathJax's outline of 21 sample lines took at
# most 660 per character (a line of m, the widest letter) and 600 for a single letter, so twice that refuses no real
# source and keeps a forged outline in proportion to what was typed; with the cap, one event holds at most 400 kB.
OUTLINE_PER_CHAR = 1_400
OUTLINE_MAX = 400_000                     # 20 lines of the 20 kB a line of prose measured
OUTLINE_KEYS = ("w", "h", "base", "paths")   # what an outline is; anything else a client sends is dropped
MARGIN_EM = 1.0                           # how far a point of the outline may lie outside its box, in ems (it measured 0.12)
CAP = 0.683                               # the font's capital height in ems: `size` is a capital's height (client/typeset.js)
MASK_POINTS_MAX = 4000
MASK_WIDTH_MIN, MASK_WIDTH_MAX = 0.5, 400.0
PATH_DATA = re.compile(r"^[MmLlHhVvCcSsQqTtZz0-9eE.,+\- \n]*$")      # SVG's path syntax without arcs
CURVE_STEPS = 8                           # line segments a curve is flattened into: a glyph of 30 px is smooth at 4×


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def invalid(ev: dict, palette) -> str | None:
    """Why a `typeset` event is malformed, or None."""
    src = ev.get("source")
    if not isinstance(src, str) or not src.strip() or len(src) > SOURCE_MAX:
        return f"a typeset object needs a source of 1 to {SOURCE_MAX} characters"
    if not (_num(ev.get("x")) and _num(ev.get("y"))):
        return "a typeset object needs x and y, its top left corner"
    if not (_num(ev.get("size")) and SIZE_MIN <= ev["size"] <= SIZE_MAX):
        return f"a typeset object's size is the height of a capital letter, from {SIZE_MIN} to {SIZE_MAX} page px"
    if ev.get("colour") is not None and ev["colour"] not in palette:
        return f"a typeset object's colour must be one of {palette}"
    if not (isinstance(ev.get("engine"), str) and 0 < len(ev["engine"]) <= 64):
        return "a typeset object names the engine that laid it out"
    if ev.get("replaces") is not None and not (isinstance(ev["replaces"], str) and ev["replaces"]):
        return "a typeset object's replaces names the text or object it retypes"
    o = ev.get("outline")
    if not (isinstance(o, dict) and _num(o.get("w")) and _num(o.get("h")) and 0 <= o["w"] <= EXTENT_MAX and 0 <= o["h"] <= EXTENT_MAX):
        return f"a typeset object's outline needs w and h, from 0 to {EXTENT_MAX:g} page px"
    paths = o.get("paths")
    if not (isinstance(paths, list) and 0 < len(paths) <= PATHS_MAX):
        return f"a typeset object's outline has 1 to {PATHS_MAX} paths"
    total = 0
    for p in paths:
        if not (isinstance(p, list) and len(p) == 7 and isinstance(p[0], str) and len(p[0]) <= D_MAX and PATH_DATA.match(p[0])
                and all(_num(v) for v in p[1:])):
            return "each path of an outline is [d, a, b, c, d, e, f]: SVG path data without arcs, and a matrix"
        total += len(p[0])
    if total > min(OUTLINE_MAX, OUTLINE_PER_CHAR * len(src)):
        return (f"a typeset object's outline has at most {OUTLINE_PER_CHAR} characters of path data per character of its source "
                f"and {OUTLINE_MAX} in all: split the text into shorter pieces")
    # every point the outline draws lies in its box, give or take an em, so that no renderer meets a point it cannot draw
    slack = MARGIN_EM * float(ev["size"]) / CAP
    try:
        rings = polygons({"x": 0.0, "y": 0.0, "outline": o})
    except (ValueError, OverflowError):
        return "a typeset object's outline has a number that is not finite"
    for ring in rings:
        for x, y in ring:
            if not (math.isfinite(x) and math.isfinite(y) and -slack <= x <= o["w"] + slack and -slack <= y <= o["h"] + slack):
                return "a typeset object's outline draws outside its box"
    return None


def mask_invalid(ev: dict) -> str | None:
    """Why a `mask` event is malformed, or None."""
    if not (isinstance(ev.get("target"), str) and ev["target"]):
        return "a mask names the typeset object it erases from"
    pts = ev.get("points")
    if not (isinstance(pts, list) and 0 < len(pts) <= MASK_POINTS_MAX and all(isinstance(q, list) and len(q) == 2 and _num(q[0]) and _num(q[1]) for q in pts)):
        return f"a mask's points are 1 to {MASK_POINTS_MAX} [x, y] in page px"
    if not (_num(ev.get("width")) and MASK_WIDTH_MIN <= ev["width"] <= MASK_WIDTH_MAX):
        return f"a mask's width is from {MASK_WIDTH_MIN} to {MASK_WIDTH_MAX:g} page px"
    return None


def materialise(ev: dict) -> dict:
    """The event as the log holds it: the client's fields and the box the outline fills; a box or masks a client sent
    are ignored."""
    out = {k: v for k, v in ev.items() if k not in ("box", "masks", "strokes")}
    out["outline"] = o = {k: ev["outline"][k] for k in OUTLINE_KEYS if k in ev["outline"]}
    x, y = float(ev["x"]), float(ev["y"])
    out["box"] = {"x0": x, "y0": y, "x1": round(x + float(o["w"]), 2), "y1": round(y + float(o["h"]), 2)}
    return out


def stroke_of(ev: dict) -> dict:
    """A `typeset` event as the fold and the client know it (client/typeset.typesetStroke): one stroke, its points the
    box's corners, with its source, outline and no mask yet."""
    x, y, w, h = float(ev["x"]), float(ev["y"]), float(ev["outline"]["w"]), float(ev["outline"]["h"])
    return {"type": "stroke", "id": ev["id"], "board": ev.get("board"), "page": ev.get("page"), "author": ev.get("author"),
            "t0": ev.get("t0"), "seq": ev.get("seq"), "ts": ev.get("ts"), "tool": "pen", "typeset": True,
            "colour": ev.get("colour") or "graphite", "width": "fine", "x": x, "y": y, "size": ev["size"], "source": ev["source"],
            "engine": ev.get("engine"), "outline": ev["outline"], "masks": [],
            "points": [[x, y, 0.5, 0, 0, 0], [x + w, y, 0.5, 0, 0, 0], [x + w, y + h, 0.5, 0, 0, 0], [x, y + h, 0.5, 0, 0, 0]]}


def shifted(stroke: dict, dx: float, dy: float) -> dict:
    """A typeset stroke moved: its place and its masks move with it (the points are moved by the caller)."""
    return {**stroke, "x": stroke["x"] + dx, "y": stroke["y"] + dy,
            "masks": [{**m, "points": [[q[0] + dx, q[1] + dy] for q in m["points"]]} for m in stroke.get("masks") or []]}


# ---- drawing the outline without a browser ----

_TOKEN = re.compile(r"[MmLlHhVvCcSsQqTtZz]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_ARITY = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "Z": 0}


def contours(d: str) -> list[list[tuple[float, float]]]:
    """The closed contours of SVG path data, curves flattened into CURVE_STEPS segments, in the path's own units."""
    out: list[list[tuple[float, float]]] = []
    cur: list[tuple[float, float]] = []
    x = y = sx = sy = 0.0
    last_c = last_q = None               # the last control point, for S and T
    cmd = None
    toks = _TOKEN.findall(d)
    i = 0

    def take(n):
        nonlocal i
        vals = [float(v) for v in toks[i:i + n]]
        if not all(math.isfinite(v) for v in vals):
            raise ValueError("a number of the path data is not finite")
        i += n
        return vals

    def close():
        nonlocal cur
        if len(cur) >= 3:
            out.append(cur)
        cur = []

    def curve(pts, k):
        for s in range(1, CURVE_STEPS + 1):
            t = s / CURVE_STEPS
            if k == 3:
                (x0, y0), (x1, y1), (x2, y2), (x3, y3) = pts
                a, b, c, e = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t * t, t ** 3
                cur.append((a * x0 + b * x1 + c * x2 + e * x3, a * y0 + b * y1 + c * y2 + e * y3))
            else:
                (x0, y0), (x1, y1), (x2, y2) = pts
                a, b, c = (1 - t) ** 2, 2 * (1 - t) * t, t * t
                cur.append((a * x0 + b * x1 + c * x2, a * y0 + b * y1 + c * y2))

    while i < len(toks):
        if toks[i].isalpha():
            cmd = toks[i]
            i += 1
            if cmd in "Zz":
                close()
                x, y = sx, sy
                last_c = last_q = None
                continue
        elif cmd is None:
            break
        up, rel = cmd.upper(), cmd.islower()
        n = _ARITY[up]
        if i + n > len(toks) or any(t.isalpha() for t in toks[i:i + n]):
            break
        v = take(n)
        ox, oy = (x, y) if rel else (0.0, 0.0)
        if up != "M" and not cur:        # drawing on after a close starts from where it closed
            cur = [(x, y)]
        if up == "M":
            close()
            x, y = ox + v[0], oy + v[1]
            sx, sy = x, y
            cur = [(x, y)]
            cmd = "l" if rel else "L"     # further pairs after a move are lines
            last_c = last_q = None
        elif up in "LHV":
            if up == "L":
                x, y = ox + v[0], oy + v[1]
            elif up == "H":
                x = (x if rel else 0.0) + v[0]
            else:
                y = (y if rel else 0.0) + v[0]
            cur.append((x, y))
            last_c = last_q = None
        elif up in "CS":
            if up == "C":
                c1 = (ox + v[0], oy + v[1])
                c2, end = (ox + v[2], oy + v[3]), (ox + v[4], oy + v[5])
            else:
                c1 = (2 * x - last_c[0], 2 * y - last_c[1]) if last_c else (x, y)
                c2, end = (ox + v[0], oy + v[1]), (ox + v[2], oy + v[3])
            curve([(x, y), c1, c2, end], 3)
            last_c, last_q = c2, None
            x, y = end
        else:                            # Q, T
            if up == "Q":
                c1, end = (ox + v[0], oy + v[1]), (ox + v[2], oy + v[3])
            else:
                c1 = (2 * x - last_q[0], 2 * y - last_q[1]) if last_q else (x, y)
                end = (ox + v[0], oy + v[1])
            curve([(x, y), c1, end], 2)
            last_q, last_c = c1, None
            x, y = end
    close()
    return out


def polygons(stroke: dict) -> list[list[list[float]]]:
    """A typeset stroke's outline as closed polygons in page px, at its place."""
    out = []
    x, y = float(stroke["x"]), float(stroke["y"])
    for d, ma, mb, mc, md, me, mf in (stroke.get("outline") or {}).get("paths") or []:
        for ring in contours(d):
            out.append([[round(ma * px + mc * py + me + x, 2), round(mb * px + md * py + mf + y, 2)] for px, py in ring])
    return out


def drawable(stroke: dict) -> list[list[list[float]]] | None:
    """A typeset stroke's polygons, or None when its outline cannot be drawn (a number out of range): the event checks
    refuse such an outline, and a renderer skips one that a log holds anyway rather than fail the whole page."""
    try:
        polys = polygons(stroke)
    except (ValueError, TypeError, KeyError, IndexError, OverflowError):
        return None
    ok = all(math.isfinite(v) and abs(v) < 1e7 for ring in polys for q in ring for v in q)
    return polys if ok else None


def render_strokes(strokes: list[dict]) -> list[dict]:
    """Strokes as stevin_ink.render draws them: a typeset object as its filled outline with its masks cleared, drawn
    first, so that ink written over it stays on top; every other stroke as it is. An object that cannot be drawn is left
    out."""
    objs = []
    for s in strokes:
        if s.get("typeset") and (polys := drawable(s)) is not None:
            objs.append({**s, "fill": polys, "clear": [{"points": m["points"], "width": m["width"]} for m in s.get("masks") or []]})
    return objs + [s for s in strokes if not s.get("typeset")]


def _inside(polys: list[list[list[float]]], x: float, y: float) -> bool:
    """Whether a point is in the outline's fill, by the even-odd rule over all its rings."""
    n = 0
    for ring in polys:
        j = len(ring) - 1
        for i in range(len(ring)):
            (xi, yi), (xj, yj) = ring[i], ring[j]
            if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
                n += 1
            j = i
    return n % 2 == 1


def mask_meets(polys: list[list[list[float]]], mask: dict) -> bool:
    """Whether a stroke of the eraser takes any of the outline: a point along it, or on its edge, in the fill."""
    r = float(mask["width"]) / 2
    pts = [tuple(q) for q in mask["points"]]
    along = list(pts)
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        steps = max(1, int(math.hypot(x1 - x0, y1 - y0) / max(r, 0.5)))
        along += [(x0 + (x1 - x0) * k / steps, y0 + (y1 - y0) * k / steps) for k in range(1, steps)]
    ring = [(math.cos(a * math.pi / 4) * r, math.sin(a * math.pi / 4) * r) for a in range(8)] + [(0.0, 0.0)]
    return any(_inside(polys, x + dx, y + dy) for x, y in along for dx, dy in ring)


def _box(points) -> tuple[float, float, float, float]:
    xs, ys = [q[0] for q in points], [q[1] for q in points]
    return min(xs), min(ys), max(xs), max(ys)


def intact(stroke: dict, strokes: list[dict] = ()) -> bool:
    """No stroke of the eraser has taken any of it and no other ink lies on its box: a lasso may read its source as what
    the page shows (R-101). A mask that takes nothing does not count; `strokes` is the page's ink, to find what was
    written over it."""
    masks = stroke.get("masks") or []
    if masks:
        polys = drawable(stroke)
        if polys is None or any(mask_meets(polys, m) for m in masks):
            return False
    x0, y0, x1, y1 = _box(stroke["points"])
    for s in strokes:
        if s.get("id") == stroke.get("id") or not s.get("points"):
            continue
        a0, b0, a1, b1 = _box(s["points"])
        if a0 <= x1 and a1 >= x0 and b0 <= y1 and b1 >= y0:
            return False
    return True
