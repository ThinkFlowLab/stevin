"""stevindraw: what a program in the sandbox draws with when its picture is to become ink on the page.

A program builds a `Drawing` (lines, circles, arrows, labels, 3D solids through `stevindraw_solid`) or makes an ordinary
matplotlib figure and hands it to `capture`; either way it ends with `.write()`, which leaves `figure.json` in the working
directory:

    {"caption": str, "width": w, "height": h,
     "polylines": [{"colour": <palette name>, "dash": bool, "weight": w (when not 1), "points": [[x, y], …],
                    "text": cap height (a label's line), "marker": width (a marker's line)}]}

in the drawing's own units, y pointing up, the lower left corner at (0, 0). `text` and `marker` let the page
keep small details readable: it scales the figure so that the smallest label is 12 px high and draws their lines thinner. Nothing here knows the page: the server
scales the figure, places it in an empty part of the mathematician's view and cuts every polyline into short strokes,
so that the eraser takes only the ink it touches (server/figures.py).

The palette has five colours and no more; any other colour asked for is taken to the nearest of them, white and
transparent ones are dropped, and every grey, however light, is graphite (`capture` prints what it changed). A line has
a `weight` instead, as the pen's ink is thicker or thinner with pressure: 1 is a figure's ordinary line,
0.3 the thinnest and 3 the thickest; `capture` takes it from matplotlib's line width (1.5 pt is 1). Text is drawn in a single-stroke Hershey font (stevindraw_font.py), so a label is ink like
handwriting and a small TeX subset is understood: ^ _ { } and \\pi, \\alpha … \\Omega, \\infty, \\pm, \\times, \\cdot,
\\le, \\ge, \\to, \\sqrt{…} and \\frac{…}{…} laid out in two dimensions, and upright \\log \\sin \\cos \\tan \\exp \\ln.

Standard library, numpy and matplotlib only. Sent with every figure program as an input file, so the tool venv needs
nothing new (agents/figure.py)."""

from __future__ import annotations

import json
import math

import numpy as np

import stevindraw_font

PALETTE = {"graphite": (0x2B, 0x2E, 0x33), "blue": (0x1F, 0x5F, 0xA8), "red": (0xB3, 0x26, 0x1E),
           "green": (0x2E, 0x7D, 0x32), "orange": (0xC9, 0x6A, 0x00)}

def _register_graphite() -> None:
    """`color="graphite"` in matplotlib: the ink's default colour, which the Experimenter's prompt names with
    the other four, is no matplotlib colour, and a figure program that uses it would fail on "'graphite' is not a
    valid value for color". The other four are matplotlib's
    own names already, and `capture` takes them to the palette's."""
    try:
        from matplotlib.colors import get_named_colors_mapping
    except ImportError:
        return
    get_named_colors_mapping().setdefault("graphite", "#{:02x}{:02x}{:02x}".format(*PALETTE["graphite"]))


_register_graphite()
MAX_POINTS = 40_000             # after simplification, over the whole figure (config/budgets.toml [figure] on the server)
MAX_INK_WIDTHS = 80             # the total length of the ink, in widths of the figure: more cannot be cut into short strokes


class FigureError(ValueError):
    """What a program is told when its figure cannot become ink; the message says what to do instead."""


# ---- colour ----

def _rgb(colour) -> tuple[float, float, float, float] | None:
    if colour is None:
        return None
    if isinstance(colour, str) and colour in PALETTE:
        r, g, b = PALETTE[colour]
        return r / 255, g / 255, b / 255, 1.0
    from matplotlib.colors import to_rgba
    try:
        return tuple(float(c) for c in to_rgba(colour))
    except ValueError as e:
        raise FigureError(f"unknown colour {colour!r}; use one of {sorted(PALETTE)}") from e


def palette_of(colour, line: bool = False) -> str | None:
    """The palette colour nearest in hue to any colour (a name, '#rrggbb', an RGB(A) tuple), or None for one that
    leaves no ink: transparent, or white. A fill or a background that is merely pale is dropped too; a pale *line*
    (the palest levels of a diverging colour map) is kept in its hue (`line=True`)."""
    if isinstance(colour, str) and colour in PALETTE:
        return colour
    rgba = _rgb(colour)
    if rgba is None or rgba[3] < 0.05:
        return None
    r, g, b, _ = rgba
    for name, rgb in PALETTE.items():           # one of the five itself, as matplotlib hands it back (graphite reads bluish)
        if max(abs(a - v / 255) for a, v in zip((r, g, b), rgb)) < 0.01:
            return name
    if min(r, g, b) > (0.95 if line else 0.82):
        return None
    import colorsys
    hue, sat, val = colorsys.rgb_to_hsv(r, g, b)
    if sat < 0.12 or val < 0.2:                  # greys and black are graphite, whatever their lightness
        return "graphite"
    best, dist = "graphite", 9.0
    for name, rgb in PALETTE.items():
        if name == "graphite":
            continue
        h = colorsys.rgb_to_hsv(*(v / 255 for v in rgb))[0]
        d = min(abs(hue - h), 1 - abs(hue - h))
        if d < dist:
            best, dist = name, d
    return best


# ---- geometry helpers ----

def _pts(points) -> np.ndarray:
    a = np.asarray(points, dtype=float)
    if a.ndim != 2 or a.shape[1] != 2:
        raise FigureError("a polyline is a list of [x, y] points")
    return a


def _simplify(a: np.ndarray, tol: float) -> np.ndarray:
    """Ramer-Douglas-Peucker, iterative, with the distance to the segment."""
    if len(a) < 3 or tol <= 0:
        return a
    keep = np.zeros(len(a), dtype=bool)
    keep[0] = keep[-1] = True
    stack = [(0, len(a) - 1)]
    while stack:
        i, j = stack.pop()
        if j <= i + 1:
            continue
        p, q = a[i], a[j]
        seg = q - p
        n = math.hypot(*seg)
        mid = a[i + 1:j]
        if n == 0:
            d = np.hypot(*(mid - p).T)
        else:                                          # to the segment, not its line: a zigzag along the chord is not straight
            t = np.clip(((mid - p) @ seg) / (n * n), 0.0, 1.0)
            d = np.hypot(*(mid - p - np.outer(t, seg)).T)
        k = int(np.argmax(d))
        if d[k] > tol:
            keep[i + 1 + k] = True
            stack += [(i, i + 1 + k), (i + 1 + k, j)]
    return a[keep]


def _clip_segment(p, q, box):
    """Liang-Barsky: the part of segment pq inside box (x0, y0, x1, y1), or None."""
    x0, y0, x1, y1 = box
    dx, dy = q[0] - p[0], q[1] - p[1]
    t0, t1 = 0.0, 1.0
    for pk, qk in ((-dx, p[0] - x0), (dx, x1 - p[0]), (-dy, p[1] - y0), (dy, y1 - p[1])):
        if pk == 0:
            if qk < 0:
                return None
        else:
            t = qk / pk
            if pk < 0:
                t0 = max(t0, t)
            else:
                t1 = min(t1, t)
    if t0 > t1:
        return None
    return (p[0] + t0 * dx, p[1] + t0 * dy), (p[0] + t1 * dx, p[1] + t1 * dy)


def clip(points, box) -> list[np.ndarray]:
    """A polyline cut to a box (x0, y0, x1, y1): the pieces inside."""
    a = _pts(points)
    out: list[list] = []
    cur: list = []
    for p, q in zip(a[:-1], a[1:]):
        c = _clip_segment(p, q, box)
        if c is None:
            if len(cur) > 1:
                out.append(cur)
            cur = []
            continue
        s, e = c
        if cur and math.hypot(cur[-1][0] - s[0], cur[-1][1] - s[1]) < 1e-9:
            cur.append(e)
        else:
            if len(cur) > 1:
                out.append(cur)
            cur = [s, e]
        if (e[0], e[1]) != (q[0], q[1]):          # left the box
            out.append(cur)
            cur = []
    if len(cur) > 1:
        out.append(cur)
    return [np.asarray(o) for o in out]


# ---- text: Hershey glyphs and a small TeX subset (the layout lives in stevindraw_font, standard library only) ----

def _layout(s: str, size: float) -> tuple[list[np.ndarray], float]:
    """Polylines of a label with its base line at y = 0 and its left end at x = 0, y up; and its advance width.
    `size` is the height of a capital letter."""
    polys, w = stevindraw_font.layout(s, size)
    return [np.asarray(p, dtype=float) for p in polys], w


def text_extent(s: str, size: float) -> tuple[float, float, float]:
    """(width, height above the base line, depth below it) of a label drawn with `label`."""
    polys, w = _layout(s, size)
    if not polys:
        return w, size, 0.0
    ys = np.concatenate([p[:, 1] for p in polys])
    return w, max(size, float(ys.max())), max(0.0, -float(ys.min()))


# ---- the drawing ----

WEIGHT_MIN, WEIGHT_MAX = 0.3, 3.0
MPL_LW = 1.5                      # matplotlib's default line width, in points: weight 1


def _weight(w) -> float:
    w = float(w)
    if not math.isfinite(w) or w <= 0:
        raise FigureError("a line's weight is a positive number (1 is an ordinary line)")
    return round(min(max(w, WEIGHT_MIN), WEIGHT_MAX), 2)


class Drawing:
    """A figure in its own units, y up. Every method returns the drawing, so calls can be chained."""

    def __init__(self, caption: str = ""):
        self.caption = caption
        self.polylines: list[dict] = []

    # the one primitive
    def polyline(self, points, colour: str = "graphite", dash: bool = False, closed: bool = False, weight: float = 1.0,
                 text: float | None = None, marker: float | None = None) -> Drawing:
        """`text`: the line is part of a label whose capital letters are that high; `marker`: part of a marker that wide.
        The page sizes the figure so that the smallest of them stays readable and draws their lines thinner."""
        a = _pts(points)
        if not np.all(np.isfinite(a)):
            raise FigureError("a polyline has a point that is not a finite number (NaN or infinity): split the curve there")
        if closed and len(a) > 1 and not np.array_equal(a[0], a[-1]):
            a = np.vstack([a, a[:1]])
        c = palette_of(colour)
        if c is None or len(a) < 2:
            return self
        pl = {"colour": c, "dash": bool(dash), "weight": _weight(weight), "points": a}
        for k, v in (("text", text), ("marker", marker)):
            if v is not None and math.isfinite(float(v)) and float(v) > 0:
                pl[k] = float(v)
        self.polylines.append(pl)
        return self

    def line(self, p, q, colour="graphite", dash=False, weight=1.0) -> Drawing:
        return self.polyline([p, q], colour, dash, weight=weight)

    def polygon(self, points, colour="graphite", dash=False, weight=1.0) -> Drawing:
        return self.polyline(points, colour, dash, closed=True, weight=weight)

    def curve(self, f, t0: float, t1: float, n: int = 400, colour="graphite", dash=False, weight=1.0) -> Drawing:
        """A parametric curve t -> (x, y), split where it is not finite."""
        t = np.linspace(t0, t1, n)
        xy = np.array([f(s) for s in t], dtype=float)
        ok = np.all(np.isfinite(xy), axis=1)
        start = None
        for i, good in enumerate(list(ok) + [False]):
            if good and start is None:
                start = i
            elif not good and start is not None:
                if i - start > 1:
                    self.polyline(xy[start:i], colour, dash, weight=weight)
                start = None
        return self

    def arc(self, centre, r: float, a0: float, a1: float, colour="graphite", dash=False, n: int | None = None, weight=1.0) -> Drawing:
        """Angles in radians, counter-clockwise from a0 to a1."""
        n = n or max(8, int(abs(a1 - a0) / (2 * math.pi) * 96))
        t = np.linspace(a0, a1, n + 1)
        return self.polyline(np.c_[centre[0] + r * np.cos(t), centre[1] + r * np.sin(t)], colour, dash, weight=weight)

    def circle(self, centre, r: float, colour="graphite", dash=False, weight=1.0) -> Drawing:
        return self.arc(centre, r, 0, 2 * math.pi, colour, dash, weight=weight)

    def ellipse(self, centre, rx: float, ry: float, angle: float = 0.0, colour="graphite", dash=False, weight=1.0) -> Drawing:
        t = np.linspace(0, 2 * math.pi, 97)
        c, s = math.cos(angle), math.sin(angle)
        x, y = rx * np.cos(t), ry * np.sin(t)
        return self.polyline(np.c_[centre[0] + c * x - s * y, centre[1] + s * x + c * y], colour, dash, weight=weight)

    def arrow(self, p, q, colour="graphite", head: float | None = None, dash=False, weight=1.0) -> Drawing:
        """From p to q, the head at q; `head` is its length (default: a fifth of the arrow; pass it so that arrows of
        very different lengths get heads of one size)."""
        p, q = np.asarray(p, float), np.asarray(q, float)
        d = q - p
        n = float(np.hypot(*d))
        if n == 0:
            return self
        h = head if head is not None else 0.2 * n
        u = d / n
        w = np.array([-u[1], u[0]])
        self.polyline([p, q], colour, dash, weight=weight)
        return self.polyline([q - h * u + 0.35 * h * w, q, q - h * u - 0.35 * h * w], colour, weight=weight)

    def dot(self, p, r: float, colour="graphite") -> Drawing:
        """A small filled dot: a circle with a spiral inside, which the pen would draw the same way."""
        t = np.linspace(0, 6 * math.pi, 60)
        rr = r * t / t[-1]
        return self.polyline(np.c_[p[0] + rr * np.cos(t), p[1] + rr * np.sin(t)], colour).circle(p, r, colour)

    def label(self, text: str, at, size: float, colour="graphite", anchor: str = "c", angle: float = 0.0, weight=1.0) -> Drawing:
        """Text in single-stroke glyphs. `size` is the height of a capital letter in the drawing's units; `anchor` is
        where `at` lies on the label: one or two of n s e w (north: its top, west: its left end), or c."""
        polys, w = _layout(text, size)
        _, hi, lo = text_extent(text, size)
        dx = -w / 2
        dy = -(hi - lo) / 2
        if "w" in anchor:
            dx = 0.0
        if "e" in anchor:
            dx = -w
        if "n" in anchor:
            dy = -hi
        if "s" in anchor:
            dy = lo
        c, s = math.cos(angle), math.sin(angle)
        for a in polys:
            b = a + [dx, dy]
            self.polyline(np.c_[at[0] + c * b[:, 0] - s * b[:, 1], at[1] + s * b[:, 0] + c * b[:, 1]], colour, weight=weight, text=size)
        return self

    def label_near(self, text: str, p, size: float, away_from, colour="graphite", gap: float | None = None) -> Drawing:
        """A label beside point p, on the side away from `away_from` (for a vertex: the centroid of its figure)."""
        p, c = np.asarray(p, float), np.asarray(away_from, float)
        v = p - c
        n = float(np.hypot(*v))
        u = v / n if n > 0 else np.array([0.0, 1.0])
        return self.label(text, p + u * (gap if gap is not None else 1.1 * size), size, colour)

    def dim(self, p, q, text: str, size: float, offset: float, colour="graphite") -> Drawing:
        """A dimension line parallel to pq at `offset` (to the left of p→q), arrows at both ends, the text at its middle."""
        p, q = np.asarray(p, float), np.asarray(q, float)
        d = q - p
        n = float(np.hypot(*d))
        w = np.array([-d[1], d[0]]) / n
        a, b = p + offset * w, q + offset * w
        self.line(p, a + 0.2 * offset * w, colour).line(q, b + 0.2 * offset * w, colour)
        m = (a + b) / 2
        self.arrow(m, a, colour, head=size * 0.8).arrow(m, b, colour, head=size * 0.8)
        return self.label(text, m + w * size * 0.9, size, colour, angle=math.atan2(d[1], d[0]) if abs(d[0]) < abs(d[1]) else 0.0)

    def add(self, other: Drawing, dx: float = 0.0, dy: float = 0.0, scale: float = 1.0) -> Drawing:
        for pl in other.polylines:
            self.polylines.append({**pl, "points": pl["points"] * scale + [dx, dy],
                                   **{k: pl[k] * scale for k in ("text", "marker") if k in pl}})
        return self

    # the output
    def bbox(self) -> tuple[float, float, float, float]:
        if not self.polylines:
            raise FigureError("the drawing is empty")
        a = np.concatenate([p["points"] for p in self.polylines])
        return float(a[:, 0].min()), float(a[:, 1].min()), float(a[:, 0].max()), float(a[:, 1].max())

    def figure(self, caption: str | None = None) -> dict:
        """The figure as the page takes it: moved to (0, 0), simplified, checked against the caps."""
        caption = " ".join(str(caption if caption is not None else self.caption).split())[:300]
        if not caption:
            raise FigureError("a figure needs a caption: say in one line what it shows")
        x0, y0, x1, y1 = self.bbox()
        w, h = x1 - x0, y1 - y0
        if w <= 0 and h <= 0:
            raise FigureError("the drawing has no extent")
        w, h = max(w, 1e-9 * max(w, h)), max(h, 1e-9 * max(w, h))
        if w / h > 40 or h / w > 40:                  # a number line is long and thin; a line of dust is not a figure
            raise FigureError(f"the drawing is {w:.3g} wide and {h:.3g} high: keep the ratio within 40 to 1")
        tol = max(w, h) / 1500
        for _ in range(6):
            # a glyph or a marker keeps its own detail: simplified at most 1/60 of its size (a tolerance of 1/1500 of
            # the figure takes the curves out of 10 pt labels, which then read as a few straight strokes)
            polys = [{"colour": p["colour"], "dash": p["dash"], "weight": p.get("weight", 1.0),
                      "points": _simplify(p["points"] - [x0, y0], min(tol, (p.get("text") or p.get("marker") or math.inf) / 60)),
                      **{k: p[k] for k in ("text", "marker") if k in p}}
                     for p in self.polylines]
            n = sum(len(p["points"]) for p in polys)
            if n <= MAX_POINTS:
                break
            tol *= 2
        else:
            raise FigureError(f"{n} points even after simplification; at most {MAX_POINTS}: draw fewer curves or levels")
        ink = sum(float(np.hypot(*np.diff(p["points"], axis=0).T).sum()) for p in polys)
        if ink > MAX_INK_WIDTHS * w:
            raise FigureError(f"the ink is {ink / w:.0f} widths of the figure long, at most {MAX_INK_WIDTHS}: a curve that "
                              "oscillates faster than the page can show (sin(1/x) near 0) must be sampled no finer than "
                              "about 1/400 of the width there, or drawn as its envelope; use fewer contour levels")
        digits = max(0, 3 - int(math.floor(math.log10(max(w, h)))))
        out = [{"colour": p["colour"], "dash": p["dash"], **({"weight": p["weight"]} if p["weight"] != 1.0 else {}),
                **{k: float(f"{p[k]:.4g}") for k in ("text", "marker") if k in p},
                "points": [[round(float(x), digits), round(float(y), digits)] for x, y in p["points"]]}
               for p in polys if len(p["points"]) > 1]
        return {"caption": caption, "width": round(w, digits), "height": round(h, digits), "polylines": out}

    def write(self, path: str = "figure.json", caption: str | None = None) -> dict:
        fig = self.figure(caption)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(fig, f, separators=(",", ":"))
        print(f"stevindraw: figure.json written: {len(fig['polylines'])} polylines, "
              f"{sum(len(p['points']) for p in fig['polylines'])} points, {fig['width']:g} x {fig['height']:g}")
        return fig


# ---- geometry that figures often need ----

def circumcircle(a, b, c) -> tuple[np.ndarray, float]:
    """The circle through three points: (centre, radius)."""
    a, b, c = (np.asarray(p, float) for p in (a, b, c))
    d = 2 * (a[0] * (b[1] - c[1]) + b[0] * (c[1] - a[1]) + c[0] * (a[1] - b[1]))
    if abs(d) < 1e-15:
        raise FigureError("the three points are collinear")
    sa, sb, sc = a @ a, b @ b, c @ c
    ux = (sa * (b[1] - c[1]) + sb * (c[1] - a[1]) + sc * (a[1] - b[1])) / d
    uy = (sa * (c[0] - b[0]) + sb * (a[0] - c[0]) + sc * (b[0] - a[0])) / d
    o = np.array([ux, uy])
    return o, float(np.hypot(*(a - o)))


def incircle(a, b, c) -> tuple[np.ndarray, float]:
    """The inscribed circle: (centre, radius)."""
    a, b, c = (np.asarray(p, float) for p in (a, b, c))
    la, lb, lc = np.hypot(*(b - c)), np.hypot(*(c - a)), np.hypot(*(a - b))
    o = (la * a + lb * b + lc * c) / (la + lb + lc)
    s = (la + lb + lc) / 2
    return o, float(math.sqrt(s * (s - la) * (s - lb) * (s - lc)) / s)


def stick_figure(d: Drawing, feet, height: float, lean: float = 0.0, colour="graphite", arms: tuple[float, float] = (-0.6, 0.6)) -> dict:
    """A stick figure standing at `feet` (the midpoint between its feet), `height` tall, leaning by `lean` radians
    (positive: to the left). Returns its points: feet, hip, neck, head centre, hands, centre of mass."""
    feet = np.asarray(feet, float)
    up = np.array([-math.sin(lean), math.cos(lean)])
    side = np.array([up[1], -up[0]])
    hip = feet + 0.47 * height * up
    neck = feet + 0.80 * height * up
    head_r = 0.09 * height
    head = neck + (head_r + 0.01 * height) * up
    shoulder = feet + 0.75 * height * up
    arm = 0.33 * height
    hands = [shoulder + arm * (math.sin(t) * side - math.cos(t) * up) for t in arms]
    fl, fr = feet - 0.12 * height * side, feet + 0.12 * height * side
    d.polyline([fl, hip, fr], colour).line(hip, neck, colour).circle(head, head_r, colour)
    for h in hands:
        d.line(shoulder, h, colour)
    return {"feet": feet, "left_foot": fl, "right_foot": fr, "hip": hip, "neck": neck, "head": head, "hands": hands,
            "centre_of_mass": feet + 0.55 * height * up, "up": up, "side": side}


# ---- matplotlib: a renderer that keeps the lines ----

PDF_FLAG = "stevindraw-pdf"


def capture(fig, caption: str, path: str = "figure.json", write: bool = True) -> dict | Drawing:
    """A matplotlib figure as ink: every line, every outline of a patch and every label is kept as a polyline in the
    palette; fills are kept as their outlines; nothing raster is allowed (use contour, not imshow or pcolormesh, and no
    colorbar). A line keeps its width as a weight (1.5 pt is 1). Every colour that is not one of the five is taken to the
    nearest, a grey to graphite, and one line of output says which were changed, so that the program's author sees it.
    Writes figure.json unless write=False, when the Drawing is returned. When the file `stevindraw-pdf` is in the working
    directory (a report's re-run of the program, server/report_build.camera_ready), also writes figure.pdf: the same
    matplotlib figure as a vector PDF with its own colours and real text, for the report."""
    import colorsys
    import os

    if write and os.path.exists(PDF_FLAG):
        fig.savefig("figure.pdf", bbox_inches="tight")

    import matplotlib.colors as mc
    changed: dict[str, list] = {}
    named = {mc.to_hex(n) for n in ("blue", "red", "green", "orange")}          # matplotlib's own "blue" is the palette's

    def ink(c, line: bool = False):
        name = palette_of(c, line=line)
        if name is not None and not (isinstance(c, str) and c in PALETTE):
            rgba = _rgb(c)
            exact = rgba is not None and max(abs(a - b / 255) for a, b in zip(rgba[:3], PALETTE[name])) < 0.02
            _, sat, val = colorsys.rgb_to_hsv(*rgba[:3])
            key = mc.to_hex(rgba[:3])
            if not exact and key not in named and not (sat < 0.12 and val < 0.35):       # black and dark greys are graphite as asked
                changed.setdefault(key, [name, 0])[1] += 1
        return name
    from matplotlib.backend_bases import RendererBase

    class InkRenderer(RendererBase):
        def __init__(self, width, height, dpi):
            super().__init__()
            self.width, self.height, self.dpi = width, height, dpi
            self.d = Drawing(caption)

        def get_canvas_width_height(self):
            return self.width, self.height

        def flipy(self):
            return False

        def points_to_pixels(self, points):
            return points * self.dpi / 72.0

        def _box(self, gc):
            r = gc.get_clip_rectangle()
            box = (0.0, 0.0, float(self.width), float(self.height))
            if r is not None:
                x0, y0, x1, y1 = r.extents
                box = (max(box[0], x0), max(box[1], y0), min(box[2], x1), min(box[3], y1))
            return box

        mark = None                                    # the width of the marker being drawn, while draw_markers runs

        def _emit(self, polys, colour, dash, box, weight):
            for p in polys:
                for piece in clip(p, box):
                    self.d.polyline(piece, colour, dash, weight=weight, marker=self.mark)

        def draw_markers(self, gc, marker_path, marker_trans, path, trans, rgbFace=None):
            ext = marker_path.get_extents(marker_trans)
            self.mark = max(float(ext.width), float(ext.height)) or None
            try:
                super().draw_markers(gc, marker_path, marker_trans, path, trans, rgbFace)
            finally:
                self.mark = None

        def draw_path(self, gc, path, transform, rgbFace=None):
            edge = gc.get_rgb()
            lw = gc.get_linewidth()
            alpha = gc.get_alpha()
            colour = None
            if lw and lw > 0 and edge is not None and (edge[3] if len(edge) > 3 else 1) * (alpha if alpha is not None else 1) > 0.05:
                colour = ink(edge, line=rgbFace is None)
            if colour is None and rgbFace is not None:
                colour = ink(rgbFace)
            if colour is None:
                return
            _, dashes = gc.get_dashes()
            polys = path.to_polygons(transform, closed_only=False)
            self._emit(polys, colour, bool(dashes), self._box(gc), _weight((lw or MPL_LW) / MPL_LW))

        def draw_text(self, gc, x, y, s, prop, angle, ismath=False, mtext=None):
            colour = ink(gc.get_rgb())
            if colour is None or not s.strip():
                return
            size = 0.7 * prop.get_size_in_points() * self.dpi / 72.0
            t = Drawing()
            t.label(s, (0, 0), size, colour, anchor="w")
            # label() with anchor "w" centres vertically; bring the base line back to y = 0
            _, hi, lo = text_extent(s, size)
            a = math.radians(angle)
            c, sn = math.cos(a), math.sin(a)
            for pl in t.polylines:
                b = pl["points"] + [0, (hi - lo) / 2]
                self.d.polylines.append({**pl, "points": np.c_[x + c * b[:, 0] - sn * b[:, 1], y + sn * b[:, 0] + c * b[:, 1]]})

        def get_text_width_height_descent(self, s, prop, ismath):
            size = 0.7 * prop.get_size_in_points() * self.dpi / 72.0
            w, hi, lo = text_extent(s, size)
            return w, hi + lo, lo

        def draw_image(self, gc, x, y, im):
            raise FigureError("a raster image cannot become ink: use contour or plot lines, not imshow, pcolormesh or a colorbar")

        def draw_quad_mesh(self, *args, **kwargs):
            raise FigureError("a mesh of filled cells cannot become ink: use contour lines (ax.contour), not pcolormesh or a colorbar")

        def draw_gouraud_triangles(self, *args, **kwargs):
            raise FigureError("shaded triangles cannot become ink: draw their edges instead")

        def option_image_nocomposite(self):
            return True

    dpi = 72.0
    fig.set_dpi(dpi)
    w, h = fig.get_size_inches() * dpi
    fig.canvas.draw()                          # the layout, with the Agg renderer's text sizes
    r = InkRenderer(w, h, dpi)
    fig.draw(r)
    if changed:
        print("stevindraw: colours taken to the palette (graphite, blue, red, green, orange; a grey is graphite): "
              + ", ".join(f"{k} → {v[0]} ×{v[1]}" for k, v in sorted(changed.items(), key=lambda kv: -kv[1][1])))
    if not write:
        return r.d
    return r.d.write(path, caption)


def solid():
    """`import stevindraw_solid` for 3D line drawings; this is only a pointer for help()."""
    import stevindraw_solid
    return stevindraw_solid
