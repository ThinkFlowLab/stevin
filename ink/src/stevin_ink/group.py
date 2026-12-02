"""Grouping strokes into rows and deciding what kind of ink a selection is: expression, group or diagram.

Pure Python over strokes in the page's own shape: each a dict with an ``id`` and ``points``, each point
``[x, y, pressure, tiltX, tiltY, dt]`` in page-space CSS px (``dt`` in ms since the stroke began; a point may stop
after the pressure, and then the stroke's span is its start alone), and ``t0``, its start in wall-clock ms.
``pointerId`` and ``author``, where given, keep two pens' strokes apart when a split stroke is rejoined.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from statistics import median

KINDS = ("expression", "group", "diagram")
SPLIT_GAP_MS = 50          # a MAX_POINTS continuation starts within this of the previous stroke's end
SPLIT_DIST = 2.0           # and within this distance of its last point
EPISODE_GAP_MS = 8000      # writing episodes, for automatic grouping later
ROW_OVERLAP = 0.4          # vertical overlap fraction that joins a unit to a row (first pass)
ROW_MERGE = 0.25           # rows overlapping by this fraction of the shorter one are one line (second pass)
SMALL_MARK = 0.25          # a unit shorter than this fraction of the median height is a dot, bar, or accent


def stroke_bbox(ev: dict) -> tuple[float, float, float, float]:
    xs = [p[0] for p in ev["points"]]
    ys = [p[1] for p in ev["points"]]
    return min(xs), min(ys), max(xs), max(ys)


def stroke_span(ev: dict) -> tuple[int, int]:
    t0 = int(ev.get("t0", 0))
    pts = ev["points"]
    return t0, t0 + (int(pts[-1][5]) if pts and len(pts[-1]) > 5 else 0)


def path_length(ev: dict) -> float:
    pts = ev["points"]
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))


def _union(a, b):
    return min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])


@dataclass
class Unit:
    """One pen-down, after rejoining strokes the client split at MAX_POINTS."""
    strokes: list[dict]
    bbox: tuple[float, float, float, float]
    t0: int
    t1: int
    length: float

    @property
    def ids(self) -> list[str]:
        return [s["id"] for s in self.strokes]

    @property
    def height(self) -> float:
        return self.bbox[3] - self.bbox[1]

    @property
    def yc(self) -> float:
        return (self.bbox[1] + self.bbox[3]) / 2


@dataclass
class Row:
    ids: list[str]
    bbox: tuple[float, float, float, float]
    height: float
    t0: int
    t1: int


@dataclass
class Group:
    kind: str
    ids: list[str]
    rows: list[Row]
    bbox: tuple[float, float, float, float]
    row_height: float
    units: list[Unit] = field(default_factory=list, repr=False)


def rejoin_splits(strokes: list[dict]) -> list[Unit]:
    """Strokes in time order; a stroke that continues the previous one (same pointer and author,
    starting where it ended, within SPLIT_GAP_MS) joins its unit."""
    units: list[Unit] = []
    for s in sorted(strokes, key=lambda e: stroke_span(e)[0]):
        t0, t1 = stroke_span(s)
        bb = stroke_bbox(s)
        if units:
            u = units[-1]
            prev = u.strokes[-1]
            p_last, p_first = prev["points"][-1], s["points"][0]
            if (s.get("pointerId") == prev.get("pointerId") and s.get("author") == prev.get("author")
                    and 0 <= t0 - u.t1 <= SPLIT_GAP_MS
                    and math.hypot(p_first[0] - p_last[0], p_first[1] - p_last[1]) <= SPLIT_DIST):
                u.strokes.append(s)
                u.bbox = _union(u.bbox, bb)
                u.t1 = max(u.t1, t1)
                u.length += path_length(s)
                continue
        units.append(Unit([s], bb, t0, t1, path_length(s)))
    return units


def episodes(units: list[Unit], gap_ms: int = EPISODE_GAP_MS) -> list[list[Unit]]:
    """Split units at pauses longer than gap_ms; used for automatic grouping of a whole page."""
    out: list[list[Unit]] = []
    for u in sorted(units, key=lambda u: u.t0):
        if out and u.t0 - out[-1][-1].t1 <= gap_ms:
            out[-1].append(u)
        else:
            out.append([u])
    return out


def rows(units: list[Unit], overlap: float = ROW_OVERLAP) -> list[Row]:
    """Lines by vertical overlap of bounding boxes; small marks join the nearest line; x order within."""
    if not units:
        return []
    med_h = median(u.height for u in units) or 1.0
    big = [u for u in units if u.height >= SMALL_MARK * med_h]
    small = [u for u in units if u.height < SMALL_MARK * med_h]
    if not big:
        big, small = units, []
    # each row with its vertical extent kept as it grows: recomputed over the row for every unit, a page of a few
    # thousand events takes minutes here; the same rows, in the same order
    groups: list[list] = []                      # [units, y0, y1]
    for u in sorted(big, key=lambda u: u.yc):
        if groups:
            cur = groups[-1]
            ov = min(cur[2], u.bbox[3]) - max(cur[1], u.bbox[1])
            if ov / max(1e-6, min(cur[2] - cur[1], u.height)) >= overlap:
                cur[0].append(u)
                cur[1], cur[2] = min(cur[1], u.bbox[1]), max(cur[2], u.bbox[3])
                continue
        groups.append([[u], u.bbox[1], u.bbox[3]])
    for u in small:
        best = min(groups, key=lambda g: abs(u.yc - (g[1] + g[2]) / 2))
        best[0].append(u)
        best[1], best[2] = min(best[1], u.bbox[1]), max(best[2], u.bbox[3])
    # Second pass, order-independent: the first pass opens a row at whichever unit comes first by
    # y-centre, so a superscript or a subscript can open a row of its own. Merge rows that overlap
    # vertically by ROW_MERGE of the shorter one; real lines overlap less than that (measured on the
    # Figure 1 page: pieces of one line overlap by 0.7 to 1.0, neighbouring lines by 0.06 to 0.24).
    changed = True
    while changed and len(groups) > 1:
        changed = False
        groups.sort(key=lambda g: g[1])
        merged: list[list] = [groups[0]]
        for g in groups[1:]:
            cur = merged[-1]
            ov = min(cur[2], g[2]) - max(cur[1], g[1])
            if ov / max(1e-6, min(cur[2] - cur[1], g[2] - g[1])) >= ROW_MERGE:
                cur[0].extend(g[0])
                cur[1], cur[2] = min(cur[1], g[1]), max(cur[2], g[2])
                changed = True
            else:
                merged.append(g)
        groups = merged
    out: list[Row] = []
    for g, _y0, _y1 in groups:
        g.sort(key=lambda u: u.bbox[0])
        bb = g[0].bbox
        for u in g[1:]:
            bb = _union(bb, u.bbox)
        out.append(Row(ids=[i for u in g for i in u.ids], bbox=bb, height=bb[3] - bb[1],
                       t0=min(u.t0 for u in g), t1=max(u.t1 for u in g)))
    out.sort(key=lambda r: r.bbox[1])
    return out


def classify(rs: list[Row], units: list[Unit], override: str | None = None) -> str:
    """One row is an expression; several are a group; a sketch is a diagram. The caller's override wins."""
    if override:
        if override not in KINDS:
            raise ValueError(f"unknown kind {override!r}")
        return override
    if not rs:
        return "group"
    row_h = median(r.height for r in rs) or 1.0
    if any(u.height > 2.5 * row_h for u in units):
        return "diagram"
    bb = rs[0].bbox
    for r in rs[1:]:
        bb = _union(bb, r.bbox)
    w, h = bb[2] - bb[0], bb[3] - bb[1]
    aspect = w / h if h else 99
    if len(rs) <= 2 and 0.6 <= aspect <= 1.6 and any(u.length > 3 * row_h for u in units):
        return "diagram"
    return "expression" if len(rs) == 1 else "group"


def group(strokes: list[dict], ids: list[str] | None = None, kind: str | None = None) -> Group:
    """The selection ``ids`` (all strokes if None) as one group with its rows and kind."""
    wanted = None if ids is None else set(ids)      # once, not per stroke
    chosen = [s for s in strokes if wanted is None or s["id"] in wanted]
    if not chosen:
        raise ValueError("no strokes selected")
    units = rejoin_splits(chosen)
    rs = rows(units)
    k = classify(rs, units, kind)
    bb = units[0].bbox
    for u in units[1:]:
        bb = _union(bb, u.bbox)
    row_h = median(r.height for r in rs) if rs else (bb[3] - bb[1])
    return Group(kind=k, ids=[i for r in rs for i in r.ids], rows=rs, bbox=bb, row_height=max(row_h, 1.0), units=units)
