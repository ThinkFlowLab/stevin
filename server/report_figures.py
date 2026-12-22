"""Figures for the report (artifact mode): a diagram row's ink as a one-page vector PDF, written here without
any library, so that the report needs nothing on the server but this file and a figure is exactly the ink the page shows.
Also the page's history as a timeline (`timeline_pdf`): who worked when, from the record, with Helvetica labels (one of
the PDF's standard fonts, so nothing is embedded).

A placed `figure` event carries its strokes as `[{colour, weight?, points: [[x, y], …]}]` in page units, y pointing down
(server/figures.py); the PDF keeps the palette's colours and the weights, y flipped, the box fitted to the ink with a
margin. A typeset object comes as `{colour, points, fill, clear}` (server/typeset.py), first: its outline filled by the
even-odd rule, then the eraser's masks painted in the paper's white, under the handwriting that follows. Text in a figure is Hershey ink already (sandbox/stevindraw), so there is no font to embed."""

from __future__ import annotations

import time

PALETTE = {"graphite": (0x2B, 0x2E, 0x33), "blue": (0x1F, 0x5F, 0xA8), "red": (0xB3, 0x26, 0x1E),
           "green": (0x2E, 0x7D, 0x32), "orange": (0xC9, 0x6A, 0x00)}
BASE_WIDTH = 0.9                 # points, at weight 1 and a figure 400 units wide
MARGIN = 6.0


def strokes_pdf(strokes: list[dict]) -> bytes | None:
    """The strokes as a PDF page in their own units (one unit, one point); None when there is no ink."""
    lines = [s for s in strokes if isinstance(s, dict) and len(s.get("points") or []) >= 1]
    xs = [p[0] for s in lines for p in s["points"]]
    ys = [p[1] for s in lines for p in s["points"]]
    if not xs:
        return None
    x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
    w, h = max(x1 - x0, 1.0) + 2 * MARGIN, max(y1 - y0, 1.0) + 2 * MARGIN
    ops = ["1 J 1 j"]                                              # round caps and joins, as the pen
    for s in lines:
        r, g, b = PALETTE.get(s.get("colour"), PALETTE["graphite"])
        if s.get("fill") is not None:          # a typeset object's outline, filled; the eraser's masks in the paper's white
            at = lambda p: (p[0] - x0 + MARGIN, h - (p[1] - y0 + MARGIN))
            ops.append(f"{r / 255:.3f} {g / 255:.3f} {b / 255:.3f} rg")
            ops.append(" ".join(f"{at(poly[0])[0]:.2f} {at(poly[0])[1]:.2f} m " + " ".join(f"{at(q)[0]:.2f} {at(q)[1]:.2f} l" for q in poly[1:]) + " h"
                                for poly in s["fill"] if len(poly) >= 3) + " f*")
            for c in s.get("clear") or []:
                pts = [at(q) for q in c["points"]] + ([at(c["points"][0])] if len(c["points"]) == 1 else [])
                ops.append(f"1 1 1 RG {float(c['width']):.2f} w {pts[0][0]:.2f} {pts[0][1]:.2f} m "
                           + " ".join(f"{x + 0.01 * (len(c['points']) == 1):.2f} {y:.2f} l" for x, y in pts[1:]) + " S")
            continue
        pts = [(p[0] - x0 + MARGIN, h - (p[1] - y0 + MARGIN)) for p in s["points"]]
        if len(pts) == 1:
            pts = pts + [(pts[0][0] + 0.01, pts[0][1])]
        ops.append(f"{r / 255:.3f} {g / 255:.3f} {b / 255:.3f} RG {BASE_WIDTH * float(s.get('weight') or 1):.2f} w")
        ops.append(f"{pts[0][0]:.2f} {pts[0][1]:.2f} m " + " ".join(f"{x:.2f} {y:.2f} l" for x, y in pts[1:]) + " S")
    return pdf_page(w, h, "\n".join(ops).encode("ascii"))


def pdf_page(w: float, h: float, content: bytes, *, font: bool = False) -> bytes:
    res = "<< /Font << /F1 5 0 R >> >>" if font else "<< >>"
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {w:.2f} {h:.2f}] /Contents 4 0 R /Resources {res} >>".encode(),
            b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream"]
    if font:
        objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{off:010d} 00000 n \n".encode() for off in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


# ---- the page's history as a timeline ----

LANES = ("Mathematician", "Chair", "Conjecturer", "Formaliser", "Genius", "Experimenter", "Librarian", "Critic")
GAP_S = 20 * 60                  # a pause longer than this is cut out of the time axis, and the cut is drawn
WIDTH, LABEL_W, ROW_H, BREAK_W = 470.0, 78.0, 15.0, 9.0
COLOUR = {"job": PALETTE["blue"], "chair": PALETTE["orange"], "say": PALETTE["orange"], "tap": PALETTE["graphite"],
          "sign": PALETTE["green"], "ink": (0x9A, 0x9D, 0xA3), "fail": PALETTE["red"]}


def timeline_items(events: list[dict]) -> list[dict]:
    """What the timeline draws, from the record: {lane, t0, t1 (seconds), what}. A job is a bar from its `told` record
    (it ends at the record's time and lasts its seconds), a reading of a lasso the Conjecturer's bar; the mathematician's
    ink, taps, messages and signatures are ticks."""
    out = []
    for e in events:
        ts = (e.get("ts") or 0) / 1000
        if not ts:
            continue
        t = e.get("type")
        if t == "told":
            agent = e.get("agent") or "?"
            lane = agent if agent in LANES else "Chair" if e.get("lane") in ("chair", "report") else None
            if lane:
                failed = str(e.get("status") or "").startswith(("failed", "error"))
                out.append({"lane": lane, "t0": ts - float(e.get("seconds") or 0), "t1": ts, "what": "fail" if failed else "chair" if lane == "Chair" else "job"})
        elif t == "recognition" and e.get("model") != "typed":
            out.append({"lane": "Conjecturer", "t0": ts - float(e.get("seconds") or 0), "t1": ts, "what": "job"})
        elif t == "stroke" and not e.get("figureId"):
            out.append({"lane": "Mathematician", "t0": ts, "t1": ts, "what": "ink"})
        elif t == "say":
            out.append({"lane": "Mathematician", "t0": ts, "t1": ts, "what": "say"})
        elif t == "request" and e.get("author") not in ("chair", "driver", "agents"):
            out.append({"lane": "Mathematician", "t0": ts, "t1": ts, "what": "tap"})
        elif t == "signature":
            out.append({"lane": "Mathematician", "t0": ts, "t1": ts, "what": "sign"})
    return out


def segments(items: list[dict], gap_s: float = GAP_S) -> list[tuple[float, float]]:
    """The stretches of time with something in them; a pause longer than `gap_s` separates two."""
    spans = sorted((min(i["t0"], i["t1"]), i["t1"]) for i in items)
    out: list[list[float]] = []
    for a, b in spans:
        if out and a - out[-1][1] <= gap_s:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, max(b, a + 1)) for a, b in out]


def _txt(s: str) -> str:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def clock(t: float, day: bool) -> str:
    return time.strftime("%m-%d %H:%M" if day else "%H:%M", time.localtime(t))


def timeline_pdf(events: list[dict]) -> bytes | None:
    """The page's history as a one-page PDF: one row per agent and one for the mathematician, time across, pauses over
    GAP_S cut out. None when the record has nothing to draw."""
    items = timeline_items(events)
    if not items:
        return None
    segs = segments(items)
    lanes = [l for l in LANES if any(i["lane"] == l for i in items)]
    total = sum(b - a for a, b in segs)
    span = WIDTH - LABEL_W - BREAK_W * (len(segs) - 1)
    # every stretch at least 24 points wide, the rest of the width shared by duration
    least = 24.0
    share = max(span - least * len(segs), 0.0)
    widths = [least + share * (b - a) / total for a, b in segs]
    x0s, x = [], LABEL_W
    for w in widths:
        x0s.append(x)
        x += w + BREAK_W

    def at(t: float) -> float:
        for (a, b), x0, w in zip(segs, x0s, widths):
            if a - 1 <= t <= b + 1:
                return x0 + w * (min(max(t, a), b) - a) / (b - a)
        return x0s[-1] + widths[-1]
    h = ROW_H * len(lanes) + 26
    top = h - 6
    ops = ["1 J 1 j"]

    def colour(rgb, stroke=True):
        r, g, b = rgb
        return f"{r / 255:.3f} {g / 255:.3f} {b / 255:.3f} {'RG' if stroke else 'rg'}"
    for k, lane in enumerate(lanes):
        y = top - ROW_H * (k + 0.5)
        ops.append(f"BT /F1 7.5 Tf {colour(PALETTE['graphite'], False)} 2 {y - 2.6:.2f} Td ({_txt(lane)}) Tj ET")
        ops.append(f"{colour((0xE3, 0xE4, 0xE6))} 0.4 w {LABEL_W:.2f} {y:.2f} m {WIDTH:.2f} {y:.2f} l S")
        for i in (i for i in items if i["lane"] == lane):
            a, b = at(i["t0"]), at(i["t1"])
            c = COLOUR[i["what"]]
            if i["what"] in ("job", "chair", "fail"):
                b = max(b, a + 1.2)
                ops.append(f"{colour(c, False)} {a:.2f} {y - 3.6:.2f} {b - a:.2f} 7.2 re f")
            elif i["what"] == "ink":
                ops.append(f"{colour(c)} 0.35 w {a:.2f} {y - 2:.2f} m {a:.2f} {y + 2:.2f} l S")
            else:
                ops.append(f"{colour(c)} 1.1 w {a:.2f} {y - 5:.2f} m {a:.2f} {y + 5:.2f} l S")
    base = top - ROW_H * len(lanes) - 2
    day = len({time.strftime("%Y%m%d", time.localtime(t)) for s in segs for t in s}) > 1
    ops.append(f"{colour(PALETTE['graphite'])} 0.5 w")
    for (a, b), x0, w in zip(segs, x0s, widths):
        ops.append(f"{x0:.2f} {base:.2f} m {x0 + w:.2f} {base:.2f} l S")
        ops.append(f"BT /F1 6 Tf {colour(PALETTE['graphite'], False)} {x0:.2f} {base - 8:.2f} Td ({_txt(clock(a, day))}) Tj ET")
        if w > 70:
            label = clock(b, day)
            ops.append(f"BT /F1 6 Tf {x0 + w - 3.4 * len(label):.2f} {base - 8:.2f} Td ({_txt(label)}) Tj ET")
        # round clock times between, about one per 80 points
        want = (b - a) / max(w / 80, 1)
        step = next((m * 60 for m in (1, 2, 5, 10, 15, 30, 60, 120, 240, 480, 1440) if m * 60 >= want), 1440 * 60)
        t = (a // step + 1) * step
        while t < b:
            xt = x0 + w * (t - a) / (b - a)
            if xt - x0 > 30 and x0 + w - xt > 30:
                ops.append(f"{xt:.2f} {base:.2f} m {xt:.2f} {base - 2:.2f} l S")
                ops.append(f"BT /F1 6 Tf {xt - 7:.2f} {base - 8:.2f} Td ({_txt(clock(t, False))}) Tj ET")
            t += step
    for x0 in x0s[1:]:                         # the cut: two short slants in the gap
        for dx in (-5.5, -2.5):
            ops.append(f"{x0 + dx - 1.5:.2f} {base - 3:.2f} m {x0 + dx + 1.5:.2f} {base + 3:.2f} l S")
    return pdf_page(WIDTH + 4, h, "\n".join(ops).encode("ascii"), font=True)
