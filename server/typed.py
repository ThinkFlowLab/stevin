"""Typed text as ink (the text tool: doc/spec/2-page/typed-text-and-keys.md).

The client sends `{type: "text", id, x, y, size, colour, source}`: where the author tapped (the text's top left corner,
page px), the height of a capital letter, the pen's colour and what was typed. The server lays the source out in the
Hershey glyphs of sandbox/stevindraw/stevindraw_font.py, the same glyphs a figure's labels are drawn with, and logs the event with
its strokes, so the record holds what was drawn and a later change to the font never moves old ink. The fold and the
client only unpack the strokes into ids `<id>.<i>`, as they unpack a placed figure's (server/figures.stroke_events).

Unlike a figure, typed text has no region and no row, is placed where the author tapped (R-83 does not apply: it is the
author's ink) and is not cut into short pieces: every stroke is one stroke of one glyph and carries the glyph's index
`g`, its `line` and its `span` in the source, so that the fold knows which characters are wholly erased and a lasso of
typed ink alone can be read exactly. The eraser takes typed strokes as it takes handwriting, part of a character
included; a text with a character partly erased is then ink."""

from __future__ import annotations

import importlib.util
import math
from pathlib import Path

FONT_PATH = Path(__file__).resolve().parent.parent / "sandbox" / "stevindraw" / "stevindraw_font.py"
_spec = importlib.util.spec_from_file_location("stevindraw_font", FONT_PATH)
font = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(font)

FONT = "hershey-2"                # the layout's version, kept in the event (2: \frac and \sqrt laid out)
SOURCE_MAX = 4000                 # characters
SIZE_MIN, SIZE_MAX = 6, 96        # page px, the height of a capital letter
WEIGHT_PER_SIZE = 1 / 20          # a figure's ordinary line (weight 1, 2.2 px) at a size of 20 px: thin enough that the
WEIGHT_MIN, WEIGHT_MAX = 0.6, 2.5 # doubled stroke of ℕ ℝ stays two strokes


def weight_of(size: float) -> float:
    return round(min(max(size * WEIGHT_PER_SIZE, WEIGHT_MIN), WEIGHT_MAX), 2)


def materialise(ev: dict) -> dict:
    """The event as the log holds it: the client's fields, and the strokes, box, weight and font the server laid out.
    Strokes a client sent are ignored."""
    x, y, size = float(ev["x"]), float(ev["y"]), float(ev["size"])
    # `wrap`: a width in page px to break lines at (the Chair's text, placed by the server); the source itself is kept
    laid = font.wrapped(ev["source"], size, float(ev["wrap"])) if isinstance(ev.get("wrap"), (int, float)) and ev["wrap"] > 0 else ev["source"]
    t = font.typeset(laid, size)
    strokes = [{**st, "points": [[round(x + px, 2), round(y + py, 2)] for px, py in st["points"]]} for st in t["strokes"]]
    out = {k: v for k, v in ev.items() if k not in ("strokes", "box", "weight", "font", "missing")}
    out.update(strokes=strokes, weight=weight_of(size), font=FONT,
               box={"x0": x, "y0": round(y + t["top"], 2), "x1": round(x + t["width"], 2), "y1": round(y + t["height"], 2)},
               **({"missing": t["missing"]} if t["missing"] else {}))
    return out


_STROKES: dict[str, tuple[dict, list[dict]]] = {}


def stroke_events(ev: dict) -> list[dict]:
    """The strokes of a laid-out `text` event as the fold and the client know strokes (client/ink.textStrokes). Kept
    between folds for the same event (unpacking them on every fold is slow); nobody changes them in place."""
    hit = _STROKES.get(ev.get("id"))
    if hit is not None and hit[0] is ev:
        return hit[1]
    if len(_STROKES) > 20_000:
        _STROKES.clear()
    out = _stroke_events(ev)
    _STROKES[ev.get("id")] = (ev, out)
    return out


def _stroke_events(ev: dict) -> list[dict]:
    base = {"type": "stroke", "board": ev.get("board"), "page": ev.get("page"), "author": ev.get("author"),
            "t0": ev.get("t0"), "seq": ev.get("seq"), "ts": ev.get("ts"), "tool": "pen", "typed": ev["id"],
            "colour": ev.get("colour") or "graphite", "width": "fine", "weight": ev.get("weight", 1)}
    return [{**base, "id": f"{ev['id']}.{i}", "g": st["g"], "line": st["line"], "span": st["span"],
             "points": [[q[0], q[1], 0.5, 0, 0, 0] for q in st["points"]]} for i, st in enumerate(ev.get("strokes") or [])]


def invalid(ev: dict, palette) -> str | None:
    """Why a `text` event is malformed, or None."""
    num = lambda k: isinstance(ev.get(k), (int, float)) and not isinstance(ev.get(k), bool) and math.isfinite(ev[k])
    src = ev.get("source")
    if not isinstance(src, str) or not src.strip() or len(src) > SOURCE_MAX:
        return f"text needs a source of 1 to {SOURCE_MAX} characters"
    if not (num("x") and num("y")):
        return "text needs x and y, where it was typed"
    if not (num("size") and SIZE_MIN <= ev["size"] <= SIZE_MAX):
        return f"a text's size is the height of a capital letter, from {SIZE_MIN} to {SIZE_MAX} page px"
    if ev.get("colour") is not None and ev["colour"] not in palette:
        return f"a text's colour must be one of {palette}"
    if ev.get("replaces") is not None and not (isinstance(ev["replaces"], str) and ev["replaces"]):
        return "a text's replaces names the text event it retypes"
    sts = ev.get("strokes")
    if sts is not None and not (isinstance(sts, list) and all(
            isinstance(st, dict) and isinstance(st.get("points"), list) and len(st["points"]) >= 2
            and all(isinstance(q, list) and len(q) == 2 for q in st["points"])
            and isinstance(st.get("g"), int) and isinstance(st.get("line"), int)
            and isinstance(st.get("span"), list) and len(st["span"]) == 2 for st in sts)):
        return "a text's strokes need at least two [x, y] points, a glyph g, a line and a span"
    return None


# ---- reading typed ink (R-101) ----

def status(ev: dict, present: dict) -> dict | None:
    """A text event as its ink stands: None when none of it is left; else
    - `current`: the source without the characters whose glyphs are wholly erased;
    - `intact`: no glyph partly erased and, on every line, every stroke left moved by one and the same offset;
    - `dx`, `dy`: the offset of its first stroke left, from where it was laid out.
    `present` maps a stroke id to the stroke as the fold has it now (moved strokes have moved points)."""
    laid = ev.get("strokes") or []
    sid = lambda i: f"{ev['id']}.{i}"
    alive = [i for i in range(len(laid)) if sid(i) in present]
    if not alive:
        return None
    by_g: dict[int, list[int]] = {}
    for i, st in enumerate(laid):
        by_g.setdefault(st["g"], []).append(i)
    left = {g: sum(sid(i) in present for i in idx) for g, idx in by_g.items()}
    partial = any(0 < n < len(by_g[g]) for g, n in left.items())
    shifts: dict[int, tuple[float, float]] = {}
    moved_apart = False
    for i in alive:
        cur, lay = present[sid(i)]["points"][0], laid[i]["points"][0]
        d = (cur[0] - lay[0], cur[1] - lay[1])
        first = shifts.setdefault(laid[i]["line"], d)
        if abs(first[0] - d[0]) > 0.05 or abs(first[1] - d[1]) > 0.05:
            moved_apart = True
    gone: set[int] = set()
    for g, n in left.items():
        if n == 0:
            a, b = laid[by_g[g][0]]["span"]
            gone.update(range(a, b))
    src = ev["source"]
    out, skipped = [], False
    for k, ch in enumerate(src):
        if k in gone:
            skipped = True
            continue
        if skipped and ch == " " and out and out[-1] == " ":     # erasing a word leaves one space, not two
            continue
        skipped = False
        out.append(ch)
    first = laid[alive[0]]["points"][0]
    cur = present[sid(alive[0])]["points"][0]
    return {"current": "".join(out).strip(" "), "intact": not partial and not moved_apart,
            "dx": round(cur[0] - first[0], 2), "dy": round(cur[1] - first[1], 2)}


def lasso_reading(state: dict, ids: list[str]) -> dict:
    """What a lasso over these strokes reads without a model, by the author's rule (R-101): when every stroke in
    it belongs to a text that is intact and wholly inside the lasso, or is a typeset object no eraser has taken from and
    no ink lies on (server/typeset.intact), {"text": the current sources in reading order, "typed": their ids}. Otherwise {"known":
    [{"textId", "source"}]} for the texts and objects that are intact and wholly inside (the reader is told they are
    exact); a text cut by the lasso, or damaged, is only ink."""
    from server import typeset            # here: typeset takes its limits from this module
    texts = {t["id"]: t for t in state.get("texts") or []}
    by_text: dict[str, set[str]] = {}
    ink_of: dict[str, set[str]] = {}
    for s in state.get("strokes") or []:
        if s.get("typed"):
            ink_of.setdefault(s["typed"], set()).add(s["id"])
    present = {s["id"]: s for s in state.get("strokes") or []}
    others = False
    objects: list[dict] = []             # typeset objects: one stroke each, so in the lasso means wholly inside
    for i in ids:
        s = present.get(i)
        if s is None:
            continue
        if s.get("typed"):
            by_text.setdefault(s["typed"], set()).add(i)
        elif s.get("typeset"):
            objects.append(s)
        else:
            others = True
    exact = [(texts[t]["y"] + texts[t]["dy"], texts[t]["x"] + texts[t]["dx"], t, texts[t]["current"])
             for t, got in by_text.items() if got == ink_of.get(t) and texts.get(t, {}).get("intact")]
    exact += [(o["y"], o["x"], o["id"], o["source"]) for o in objects if typeset.intact(o, state.get("strokes") or [])]
    exact.sort()
    if (by_text or objects) and not others and len(exact) == len(by_text) + len(objects):
        return {"text": "\n".join(e[3] for e in exact), "typed": [e[2] for e in exact]}
    return {"known": [{"textId": e[2], "source": e[3]} for e in exact]}
