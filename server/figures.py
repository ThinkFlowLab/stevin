"""A figure an agent drew, made ink on the page.

The Experimenter's plots and the Genius's diagrams come from a program in the sandbox (sandbox/stevindraw) as polylines in
their own units, y up, and nothing else: no position, no size. Here, by fixed rules and without a model:

- `check`: the palette, finite numbers, the caps of config/budgets.toml [figure];
- `scale` and `place`: a width of 45 % of the mathematician's last view (the `view` event), or more where its smallest
  label would be under 12 px high, in the first empty rectangle nearest the view's centre, at or below it
  before above it; else just below the lowest ink under the view;
- `cut`: every polyline cut into strokes of at most SEG_PX page px, dashes into dashes, so that the whole-stroke eraser
  takes only the ink under it and the rest of the figure stays; a label's line as thick as typed text of its size, a
  marker's thin enough to show its shape, a large label's curves rounded;
- `row`: the claim of kind `diagram` the server writes for it, ref `f<n>`, whose ink is the figure and whose `from` is
  the row that asked for it; forgetting that row leaves the figure alone. A figure drawn again on a Redraw tap
  is placed by the same rules, beside the old one, and its row says `redraw`.

The placed `figure` event carries its strokes as `[{colour, weight?, points: [[x, y], …]}]`; stroke i has the id
`<figure id>.i` and the points [x, y, 0.5, 0, 0, 0] of a pen stroke (server/store.fold expands them, client/app.js the
same). A line's `weight` (1 when absent, between WEIGHT_MIN and WEIGHT_MAX) is its thickness relative to a
figure's ordinary line, as the pen's ink is thicker or thinner with pressure; the colour stays in the palette. No figure
carries a mark: a figure is ink, and a `diagram` is never formalised (server/marks.FORMALISABLE_KINDS).

Pure Python, standard library only."""

from __future__ import annotations

import math
import re
import tomllib
from pathlib import Path

PALETTE = ("graphite", "blue", "red", "green", "orange")
FIGURE_KINDS = ("plot", "diagram")
FIGURE_AUTHORS = ("experimenter", "genius", "chair")      # chair: the tutor's
MIN_SEG_PX = 0.5               # the shortest segment a stroke keeps (see cut)
SEG_PX = 10.0                  # the longest stroke of a figure, in page px: about two eraser widths at zoom 1
DASH_PX, GAP_PX = 6.0, 5.0     # a dashed line (a hidden edge)
MARGIN_PX = 24.0               # free space kept around a figure
GRID_PX = 40.0                 # the step of the search for an empty place
WEIGHT_MIN, WEIGHT_MAX = 0.3, 3.0      # a line's thickness, relative to a figure's ordinary line (sandbox/stevindraw)
DEFAULTS = {"max_points": 40_000, "max_polylines": 6_000, "max_segments": 8_000, "view_fraction": 0.45,
            "min_width_px": 280, "max_width_px": 900, "max_height_px": 900, "min_text_px": 12, "min_mark_px": 6}
# Small details: with every line 2.2 px whatever it draws and the figure 45 % of the view whatever its text, 10 pt
# labels come out 4 to 6 px high, two or three line widths, and cannot be read. A label's capital letters are at least
# `min_text_px` high and a marker `min_mark_px` wide, the figure growing
# for them; their lines are drawn as typed text's are (server/typed.py), about a twentieth of their height.
FIGURE_LINE_PX = 2.2           # a figure's ordinary line on the page (client/ink.js FIGURE_SIZE)
TEXT_WEIGHT_PER_PX = 1 / 20    # a label's line weight per px of its capital letters, as typed text (server/typed.py)
TEXT_WEIGHT_MIN, TEXT_WEIGHT_MAX = 0.6, 2.5
MARK_LINES = 4                 # a marker is at least this many of its own line widths across
ROUND_TEXT_PX = 20             # from this height on, a label's curves are rounded: their corners show
CORNER_DEG = 50                # a turn sharper than this is a corner of the glyph (v, k, 4), kept
_BUDGETS = Path(__file__).resolve().parent.parent / "config" / "budgets.toml"


def caps(path: Path = _BUDGETS) -> dict:
    try:
        with open(path, "rb") as f:
            return {**DEFAULTS, **(tomllib.load(f).get("figure") or {})}
    except (OSError, tomllib.TOMLDecodeError):
        return dict(DEFAULTS)


def _num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def check(fig: dict, limits: dict | None = None) -> str | None:
    """Why an agent's figure cannot go on the page, or None."""
    lim = limits or DEFAULTS
    if fig.get("kind") not in FIGURE_KINDS:
        return f"figure kind must be one of {FIGURE_KINDS}"
    if not isinstance(fig.get("claimId"), str) or not fig["claimId"]:
        return "figure needs the claimId of the row it was drawn for"
    cap = fig.get("caption")
    if not isinstance(cap, str) or not cap.strip() or len(cap) > 300:
        return "figure needs a caption of at most 300 characters"
    if not (_num(fig.get("width")) and _num(fig.get("height")) and fig["width"] > 0 and fig["height"] > 0):
        return "figure needs a positive width and height"
    pls = fig.get("polylines")
    if not isinstance(pls, list) or not pls or len(pls) > lim["max_polylines"]:
        return f"figure needs between 1 and {lim['max_polylines']} polylines"
    n = 0
    for p in pls:
        if not isinstance(p, dict) or p.get("colour") not in PALETTE:
            return f"a polyline's colour must be one of {PALETTE}"
        if "weight" in p and not (_num(p["weight"]) and WEIGHT_MIN <= p["weight"] <= WEIGHT_MAX):
            return f"a polyline's weight must be a number from {WEIGHT_MIN} to {WEIGHT_MAX}"
        if any(k in p and not (_num(p[k]) and p[k] > 0) for k in ("text", "marker")):
            return "a polyline's text (a label's height) and marker (a marker's width) are positive numbers"
        pts = p.get("points")
        if not isinstance(pts, list) or len(pts) < 2:
            return "a polyline needs at least two points"
        if not all(isinstance(q, list) and len(q) == 2 and _num(q[0]) and _num(q[1]) for q in pts):
            return "a point is [x, y], two finite numbers"
        n += len(pts)
    if n > lim["max_points"]:
        return f"the figure has {n} points, at most {lim['max_points']}"
    return too_small(fig, lim)


def smallest(fig: dict, key: str) -> float | None:
    """The smallest label height (`text`) or marker width (`marker`) of a figure, in its own units; None when it has none."""
    got = [p[key] for p in fig.get("polylines") or [] if isinstance(p, dict) and _num(p.get(key))]
    return min(got) if got else None


def detail_scale(fig: dict, limits: dict | None = None, keys: tuple = ("text", "marker")) -> float:
    """The least page px per unit at which every label and marker of the figure is readable; 0 when it has neither."""
    lim = {**DEFAULTS, **(limits or {})}
    need = 0.0
    for key, px in (("text", lim["min_text_px"]), ("marker", lim["min_mark_px"])):
        if key not in keys:
            continue
        least = smallest(fig, key)
        if least:
            need = max(need, px / least)
    return need


def max_scale(fig: dict, limits: dict | None = None) -> float:
    lim = {**DEFAULTS, **(limits or {})}
    return min(lim["max_width_px"] / fig["width"], lim["max_height_px"] / fig["height"])


def too_small(fig: dict, limits: dict | None = None) -> str | None:
    """Why a figure's labels cannot be made readable on the page however it is scaled, with the numbers to fix it by; or
    None. A marker too small for `min_mark_px` is not refused: its line is drawn thinner (`line_weight`)."""
    lim = {**DEFAULTS, **(limits or {})}
    most = max_scale(fig, lim)
    if detail_scale(fig, lim, ("text",)) <= most * 1.0001:
        return None
    # the page's box is square (FIGURE_RULES says so), so a label's least size is a fraction of the larger side
    w, h, t = fig["width"], fig["height"], smallest(fig, "text")
    side, box = max(w, h), max(lim["max_width_px"], lim["max_height_px"])
    return (f"the figure is {w:.3g} by {h:.3g} and the page draws it at most {lim['max_width_px']} by {lim['max_height_px']} px; "
            f"its smallest label is {t:.3g} high, 1/{side / t:.0f} of the figure's larger side, and would be {t * most:.1f} px on the "
            f"page (at least {lim['min_text_px']}): labels must be at least 1/{box / lim['min_text_px']:.0f} of the figure's larger side. In matplotlib: a smaller figure (figsize about (5, 3.5)) or larger text (fontsize 11 or "
            "more for every label, tick labels and legend included: plt.rcParams['font.size'] = 11) and markersize 4 or "
            "more; in stevindraw: a larger label size")


def view_of(events: list[dict]) -> dict | None:
    """The mathematician's last view of the page, from the client's `view` events."""
    for e in reversed(events):
        if e.get("type") == "view" and all(_num(e.get(k)) for k in ("x0", "y0", "x1", "y1")) and e["x1"] > e["x0"] and e["y1"] > e["y0"]:
            return {k: float(e[k]) for k in ("x0", "y0", "x1", "y1")}
    return None


def occupied(state: dict) -> list[tuple[float, float, float, float]]:
    """Boxes of what is on the page: every live stroke and every region's loop."""
    out = []
    for s in state.get("strokes") or []:
        pts = s.get("points") or []
        if pts:
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            out.append((min(xs), min(ys), max(xs), max(ys)))
    for r in state.get("regions") or []:
        poly = r.get("polygon") or []
        if poly:
            xs, ys = [p[0] for p in poly], [p[1] for p in poly]
            out.append((min(xs), min(ys), max(xs), max(ys)))
    return out


def default_view(boxes: list[tuple]) -> dict:
    """With no view logged: the size of a laptop's page at zoom 1, at the top left of the ink or of the page."""
    x0 = min((b[0] for b in boxes), default=0.0)
    y0 = min((b[1] for b in boxes), default=0.0)
    return {"x0": x0, "y0": y0, "x1": x0 + 1200.0, "y1": y0 + 800.0}


def scale(fig: dict, view: dict, limits: dict | None = None) -> float:
    """Page px per unit of the figure: 45 % of the view's width, within [min, max] px, and at most 80 % of its height;
    larger where a label or a marker would otherwise be too small to read (`detail_scale`)."""
    lim = {**DEFAULTS, **(limits or {})}
    vw, vh = view["x1"] - view["x0"], view["y1"] - view["y0"]
    w = min(max(lim["view_fraction"] * vw, lim["min_width_px"]), lim["max_width_px"])
    s = w / fig["width"]
    tall = max(0.8 * vh, lim["min_width_px"]) / fig["height"]
    # the smallest label and marker readable come first: the figure grows for them, up to the largest the page draws
    return min(max(min(s, tall), detail_scale(fig, lim)), max_scale(fig, lim))


def _free(r, boxes, margin: float) -> bool:
    x0, y0, x1, y1 = r[0] - margin, r[1] - margin, r[2] + margin, r[3] + margin
    return not any(b[0] < x1 and b[2] > x0 and b[1] < y1 and b[3] > y0 for b in boxes)


def place(w: float, h: float, view: dict, boxes: list[tuple], margin: float = MARGIN_PX, step: float = GRID_PX) -> tuple[float, float]:
    """The top left corner of a w x h rectangle: the empty place in the view nearest its centre, those at or below the
    centre first (a page is read downwards); if the view has none, just below the lowest ink under the view, centred."""
    cx, cy = (view["x0"] + view["x1"]) / 2, (view["y0"] + view["y1"]) / 2
    lo_x, hi_x = view["x0"] + margin, view["x1"] - margin - w
    lo_y, hi_y = view["y0"] + margin, view["y1"] - margin - h
    if hi_x >= lo_x and hi_y >= lo_y:
        nx, ny = int((hi_x - lo_x) // step) + 1, int((hi_y - lo_y) // step) + 1
        cands = []
        for i in range(nx + 1):
            x = min(lo_x + i * step, hi_x)
            for j in range(ny + 1):
                y = min(lo_y + j * step, hi_y)
                dx, dy = x + w / 2 - cx, y + h / 2 - cy
                cands.append((dy < -step / 2, dx * dx + dy * dy, x, y))
        for _, _, x, y in sorted(cands):
            if _free((x, y, x + w, y + h), boxes, margin):
                return round(x, 1), round(y, 1)
    x = cx - w / 2
    under = [b[3] for b in boxes if b[0] < x + w + margin and b[2] > x - margin]
    y = max(under, default=cy - h / 2) + 2 * margin
    return round(x, 1), round(y, 1)


def _cut_line(pts: list[tuple[float, float]], on: float, off: float = 0.0) -> list[list[tuple[float, float]]]:
    """A page polyline as pieces of at most `on` px along it; with `off`, a gap of that length between pieces."""
    out: list[list[tuple[float, float]]] = []
    cur: list[tuple[float, float]] = [pts[0]]
    left, drawing = on, True
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        seg = math.hypot(bx - ax, by - ay)
        t = 0.0
        while seg - t > left:
            t += left
            p = (ax + (bx - ax) * t / seg, ay + (by - ay) * t / seg)
            if drawing:
                cur.append(p)
                out.append(cur)
            if off > 0:
                drawing = not drawing
                left = off if not drawing else on
            else:
                left = on
            cur = [p]
        left -= seg - t
        if drawing:
            cur.append((bx, by))
        else:
            cur = [(bx, by)]
    if drawing and len(cur) > 1 and (math.hypot(cur[-1][0] - cur[0][0], cur[-1][1] - cur[0][1]) > 0.5 or not out):
        out.append(cur)                 # a last scrap of a line is dropped; a line that is all scrap (a dot, a decimal point) is kept
    return out


def line_weight(p: dict, s: float) -> float:
    """A polyline's weight on the page at s px per unit: a label's follows its height, as typed text's does; a marker's
    is thin enough that it is MARK_LINES of its lines across; any other line keeps its own."""
    w = float(p.get("weight", 1))
    if _num(p.get("text")):
        w = min(max(p["text"] * s * TEXT_WEIGHT_PER_PX, TEXT_WEIGHT_MIN), TEXT_WEIGHT_MAX)
    elif _num(p.get("marker")):
        w = min(w, p["marker"] * s / (MARK_LINES * FIGURE_LINE_PX))
    return round(min(max(w, WEIGHT_MIN), WEIGHT_MAX), 2)


def rounded(pts: list[tuple[float, float]], rounds: int = 2) -> list[tuple[float, float]]:
    """A glyph's polyline with its curves rounded (Chaikin's corner cutting) and its corners kept: the single-stroke
    font draws an o in a dozen straight pieces, which show once a label is large on the page."""
    if len(pts) < 3:
        return pts
    keep = {0, len(pts) - 1}
    for i in range(1, len(pts) - 1):
        (ax, ay), (bx, by), (cx, cy) = pts[i - 1], pts[i], pts[i + 1]
        u, v = (bx - ax, by - ay), (cx - bx, cy - by)
        nu, nv = math.hypot(*u), math.hypot(*v)
        if nu == 0 or nv == 0:
            continue
        cos = (u[0] * v[0] + u[1] * v[1]) / (nu * nv)
        if math.degrees(math.acos(max(-1.0, min(1.0, cos)))) > CORNER_DEG:
            keep.add(i)
    out: list[tuple[float, float]] = []
    marks = sorted(keep)
    for a, b in zip(marks, marks[1:]):                 # each run between corners is cut on its own, its ends kept
        run = pts[a:b + 1]
        for _ in range(rounds):
            if len(run) < 3:
                break
            nxt = [run[0]]
            for (px, py), (qx, qy) in zip(run, run[1:]):
                nxt += [(0.75 * px + 0.25 * qx, 0.75 * py + 0.25 * qy), (0.25 * px + 0.75 * qx, 0.25 * py + 0.75 * qy)]
            nxt.append(run[-1])
            run = nxt[:1] + nxt[2:-2] + nxt[-1:] if len(nxt) > 4 else nxt
        out += run if not out else run[1:]
    return out


def cut(fig: dict, x: float, y: float, s: float) -> list[dict]:
    """The figure's polylines as short strokes in page coordinates, its top left corner at (x, y), s px per unit."""
    h = fig["height"]
    out = []
    for p in fig["polylines"]:
        pts = [(round(x + s * q[0], 1), round(y + s * (h - q[1]), 1)) for q in p["points"]]
        if _num(p.get("text")) and p["text"] * s >= ROUND_TEXT_PX:
            pts = [(round(a, 1), round(b, 1)) for a, b in rounded(pts)]
        # a solid line in equal pieces of at most SEG_PX: cut at SEG_PX with the rest left over, a line would end in a piece
        # of 1 to 3 px, and the page's outline (perfect-freehand) skips every point within 3 px of a stroke's end, so a short
        # piece that turns would lose its middle and draw a blob (the top of a label's 0)
        length = sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
        pieces = _cut_line(pts, DASH_PX, GAP_PX) if p.get("dash") else _cut_line(pts, length / max(1, math.ceil(length / SEG_PX - 1e-9)) + 1e-6)
        weight = line_weight(p, s)
        for piece in pieces:
            # no segment under MIN_SEG_PX: the page's outline takes a stroke's ends' direction from its first and last
            # segments, and one of 0 or 0.1 px at a turn (a cut just beside a glyph's corner) flares into a blob (the top
            # of a label's 0); the inner point goes, the ends stay where the pieces meet
            piece = [(round(a, 1), round(b, 1)) for a, b in piece]
            clean = [piece[0]]
            for q in piece[1:-1]:
                if math.dist(q, clean[-1]) >= MIN_SEG_PX:
                    clean.append(q)
            if len(piece) > 1 and piece[-1] != clean[0]:
                if len(clean) > 1 and math.dist(piece[-1], clean[-1]) < MIN_SEG_PX:
                    clean[-1] = piece[-1]
                else:
                    clean.append(piece[-1])
            if len(clean) == 1:                         # a dot: a stroke the pen would make by touching the glass
                clean.append((round(clean[0][0] + 0.6, 1), clean[0][1]))
            out.append({"colour": p["colour"], **({"weight": weight} if weight != 1 else {}),
                        "points": [[a, b] for a, b in clean]})
    return out


def placed(ev: dict, events: list[dict], state: dict, limits: dict | None = None) -> dict | str:
    """An agent's figure event made ready for the log: placed, cut, the abstract polylines dropped. Or why not."""
    lim = limits or caps()
    why = check(ev, lim)
    if why:
        return why
    boxes = occupied(state)
    view = view_of(events) or default_view(boxes)
    s = scale(ev, view, lim)
    w, h = ev["width"] * s, ev["height"] * s
    x, y = place(w, h, view, boxes)
    strokes = cut(ev, x, y, s)
    if len(strokes) > lim["max_segments"]:
        return (f"the figure makes {len(strokes)} strokes on the page, at most {lim['max_segments']}: "
                "draw fewer or shorter curves (fewer contour levels, a coarser sampling where a curve oscillates)")
    if not strokes:
        return "the figure leaves no ink"
    out = {k: v for k, v in ev.items() if k != "polylines"}
    least = smallest(ev, "text")
    out.update(at={"x": x, "y": y, "scale": round(s, 4), "w": round(w, 1), "h": round(h, 1),
                   **({"textPx": round(least * s, 1)} if least else {})}, strokes=strokes,
               view=view)
    return out


def stroke_events(fig: dict) -> list[dict]:
    """The strokes of a placed figure as the fold and the client know strokes."""
    base = {"type": "stroke", "board": fig.get("board"), "page": fig.get("page"), "author": fig.get("author"),
            "t0": fig.get("t0"), "seq": fig.get("seq"), "ts": fig.get("ts"), "tool": "pen", "figureId": fig["id"]}
    return [{**base, "id": f"{fig['id']}.{i}", "colour": st["colour"], "width": "fine", **({"weight": st["weight"]} if "weight" in st else {}),
             "points": [[q[0], q[1], 0.5, 0, 0, 0] for q in st["points"]]} for i, st in enumerate(fig.get("strokes") or [])]


def loop(fig: dict, pad: float = 12.0) -> list[list[float]]:
    """The region's loop: the rectangle around the placed figure."""
    a = fig["at"]
    x0, y0, x1, y1 = a["x"] - pad, a["y"] - pad, a["x"] + a["w"] + pad, a["y"] + a["h"] + pad
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def short_of(caption: str, taken: set[str]) -> str:
    stem = "fig-" + "-".join(re.sub(r"[^a-z0-9]+", " ", caption.lower()).split()[:3])
    stem = stem[:24].rstrip("-") or "fig"
    return next(s for s in [stem] + [f"{stem[:27]}-{i}" for i in range(2, 999)] if s not in taken)


def row(fig: dict, state: dict, written: set[str]) -> dict:
    """The claim of kind `diagram` the server writes for a placed figure (ref f<n>)."""
    base = f"c-{fig['id']}"
    cid = next(i for i in [base] + [f"{base}-{n}" for n in range(2, 99)] if i not in written)
    return {"type": "claim", "id": cid, "board": fig.get("board"), "page": fig.get("page"), "author": "server",
            "t0": fig.get("t0"), "strokeIds": [f"{fig['id']}.{i}" for i in range(len(fig["strokes"]))],
            "short": short_of(fig["caption"], {c.get("short") for c in state.get("claims") or []}),
            "prose": " ".join(fig["caption"].split()), "symbols": {}, "dependsOn": [], "kind": "diagram",
            "buttons": ["redraw", "ideas", "literature"], "proposedBy": fig.get("author"), "figureId": fig["id"],
            "from": fig["claimId"], **({"redraw": True} if fig.get("redraw") else {}),
            **({"requestId": fig["requestId"]} if fig.get("requestId") else {}),
            **({"replyId": fig["replyId"]} if fig.get("replyId") else {}),
            **({"evidenceId": fig["evidenceId"]} if fig.get("evidenceId") else {})}
