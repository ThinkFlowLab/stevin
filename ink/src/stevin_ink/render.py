"""Render strokes to a PNG for a model that reads images. Pillow only. Width follows pressure with the
constants of Stevin's page (size 6, thinning 0.6); the browser's perfect-freehand outline is approximated by
round-capped segments, a sub-pixel difference at the render scale. A stroke drawn by a program rather than a pen
(`width: "fine"`) has the even width the page gives it, FIGURE_SIZE times its `weight`, so the image has the
thicknesses the writer sees. A stroke with `fill` (closed polygons in page coordinates) is a shape filled by the
even-odd rule instead of a line through its points, such as printed text given as glyph outlines; its `clear`
(polylines with a `width`) are taken out of that fill only, and other strokes' ink stays. Its points give its box
(README, *Filled shapes*).
"""

from __future__ import annotations

import io
from statistics import median

from PIL import Image, ImageChops, ImageDraw

SIZE = 6.0
THINNING = 0.6
FIGURE_SIZE = 2.2          # a figure's ordinary line, as client/ink.js draws it
PAD = 12.0
TARGET_ROW = 48.0
MIN_SCALE, MAX_SCALE = 1.0, 4.0
MAX_WIDTH = 2048
SUPERSAMPLE = 2
INK = (0, 0, 0)
PAPER = (255, 255, 255)


def width_for(pressure: float) -> float:
    p = min(max(float(pressure), 0.0), 1.0)
    return SIZE * (1.0 - THINNING * (1.0 - p))


def bbox_of(strokes: list[dict]) -> tuple[float, float, float, float]:
    xs = [p[0] for s in strokes for p in s["points"]]
    ys = [p[1] for s in strokes for p in s["points"]]
    return min(xs), min(ys), max(xs), max(ys)


def render(strokes: list[dict], row_height: float | None = None, *, pad: float = PAD,
           target_row: float = TARGET_ROW, max_width: int = MAX_WIDTH) -> tuple[bytes, dict]:
    """PNG of the strokes cropped to their box; returns (png_bytes, transform).

    transform = {x0, y0, scale, width, height}: page (x, y) maps to pixel ((x - x0) * scale, (y - y0) * scale).
    """
    if not strokes:
        raise ValueError("nothing to render")
    x0, y0, x1, y1 = bbox_of(strokes)
    x0, y0, x1, y1 = x0 - pad, y0 - pad, x1 + pad, y1 + pad
    w_page, h_page = max(x1 - x0, 1.0), max(y1 - y0, 1.0)
    if row_height is None:
        row_height = median((s_bbox[3] - s_bbox[1]) for s_bbox in (bbox_of([s]) for s in strokes)) or 1.0
    scale = min(max(target_row / max(row_height, 1.0), MIN_SCALE), MAX_SCALE)
    if w_page * scale > max_width:
        scale = max_width / w_page
    W, H = max(int(round(w_page * scale)), 1), max(int(round(h_page * scale)), 1)
    ss = SUPERSAMPLE
    img = Image.new("RGB", (W * ss, H * ss), PAPER)
    draw = ImageDraw.Draw(img)
    k = scale * ss
    for s in strokes:
        if s.get("fill") is not None:
            _fill(img, s, x0, y0, k)
            continue
        pts = s["points"]
        prev = None
        even = FIGURE_SIZE * float(s.get("weight") or 1) if s.get("width") == "fine" else None
        for p in pts:
            x, y = (p[0] - x0) * k, (p[1] - y0) * k
            r = (even if even is not None else width_for(p[2])) * k / 2
            draw.ellipse([x - r, y - r, x + r, y + r], fill=INK)
            if prev is not None:
                draw.line([prev[0], prev[1], x, y], fill=INK, width=max(int(round(2 * min(r, prev[2]))), 1))
            prev = (x, y, r)
    if ss > 1:
        img = img.resize((W, H), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue(), {"x0": round(x0, 1), "y0": round(y0, 1), "scale": round(scale, 4), "width": W, "height": H}


def _fill(img: Image.Image, s: dict, x0: float, y0: float, k: float) -> None:
    """A filled stroke: its polygons by the even-odd rule, each drawn in its own box and joined by exclusive or, then its
    `clear` lines taken out, then the ink laid through that mask."""
    mask = Image.new("1", img.size, 0)
    for poly in s["fill"]:
        pts = [((p[0] - x0) * k, (p[1] - y0) * k) for p in poly]
        if len(pts) < 3:
            continue
        bx0, by0 = max(int(min(p[0] for p in pts)) - 1, 0), max(int(min(p[1] for p in pts)) - 1, 0)
        bx1, by1 = min(int(max(p[0] for p in pts)) + 2, img.width), min(int(max(p[1] for p in pts)) + 2, img.height)
        if bx1 <= bx0 or by1 <= by0:
            continue
        layer = Image.new("1", (bx1 - bx0, by1 - by0), 0)
        ImageDraw.Draw(layer).polygon([(p[0] - bx0, p[1] - by0) for p in pts], fill=1)
        box = (bx0, by0, bx1, by1)
        mask.paste(ImageChops.logical_xor(mask.crop(box), layer), box)
    draw = ImageDraw.Draw(mask)
    for c in s.get("clear") or []:
        r = float(c["width"]) * k / 2
        line = [((p[0] - x0) * k, (p[1] - y0) * k) for p in c["points"]]
        for x, y in line:
            draw.ellipse([x - r, y - r, x + r, y + r], fill=0)
        if len(line) > 1:
            draw.line(line, fill=0, width=max(int(round(2 * r)), 1))
    img.paste(INK, mask=mask)


def point_in_polygon(x: float, y: float, polygon: list) -> bool:
    inside = False
    n = len(polygon)
    j = n - 1
    for i in range(n):
        xi, yi = polygon[i][0], polygon[i][1]
        xj, yj = polygon[j][0], polygon[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def enclosed(strokes: list[dict], polygon: list, fraction: float = 0.8) -> list[dict]:
    """The strokes with at least `fraction` of their points inside the polygon (same rule as client/lasso.js)."""
    if len(polygon) < 3:
        return []
    out = []
    for s in strokes:
        pts = s["points"]
        inside = sum(1 for p in pts if point_in_polygon(p[0], p[1], polygon))
        if pts and inside / len(pts) >= fraction:
            out.append(s)
    return out


def render_page_region(strokes: list[dict], polygon: list, row_height: float | None = None) -> tuple[bytes, dict]:
    return render(enclosed(strokes, polygon), row_height)
