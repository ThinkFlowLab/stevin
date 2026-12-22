"""Typed text as ink (server/typed.py): the server lays the source out in the Hershey glyphs that figure labels
use, logs the event with its strokes, and the fold unpacks them as any other ink, each tagged with its glyph, line and
span; the eraser, restore, move and recolour work on them unchanged."""

import json
import math
from pathlib import Path

import pytest

from server import typed
from server.app import make_app
from server.store import fold, validate
from conftest import as_driver

font = typed.font
GOLDEN = Path(__file__).parent / "fixtures" / "figures" / "labels-golden.json"


def text(**kw):
    ev = {"type": "text", "id": "t-1", "board": "t", "page": "1", "author": "author1", "t0": 5000,
          "x": 100.0, "y": 200.0, "size": 18, "colour": "blue", "source": "x + 1 = 2"}
    ev.update(kw)
    return ev


def logged(*evs):
    out = []
    for i, ev in enumerate(evs):
        ev = typed.materialise(ev) if ev["type"] == "text" else ev
        out.append(dict(ev, seq=i + 1, ts=1000 + i))
    return out


def stroke(i, x0, y0, x1, y1):
    return {"type": "stroke", "id": f"s-{i}", "board": "t", "page": "1", "author": "author1", "t0": 1000 + i, "tool": "pen",
            "colour": "graphite", "points": [[x0, y0, 0.5, 0, 0, 0], [x1, y1, 0.5, 0, 0, 16]]}


# ---- the font ----

# What Lean's input method commonly produces, and what a mathematician types or pastes: every one has a glyph of its own.
COMMON = ("∀∃∄∈∉∋⊆⊂⊇⊃⊄⊈∪∩⋃⋂∖∅ℕℤℚℝℂ𝔹∧∨¬→←↔⇒⇐⇔↦↑↓⟶≤≥≰≱≠≈≡≃≅∼≪≫∣∤‖⌊⌋⌈⌉⟨⟩⟦⟧∘•·×÷±∞∑∏∫∂∇⊓⊔⊤⊥⊢ℓ′°⊕⊗∎…√"
          "αβγδεζηθικλμνξοπρστυφχψωΓΔΘΛΞΠΣΦΨΩΑΒΕΖΗΙΚΜΝΟΡΤΥΧϕϑϵ"
          "₀₁₂₃₄₅₆₇₈₉₊₋ᵢⱼₖₗₘₙₚₜₓ⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻ⁿⁱᵀᶜᵃᵇ"
          + "".join(chr(c) for c in range(33, 127)))


def test_every_common_character_has_a_glyph():
    t = font.typeset(COMMON, 20)
    assert t["missing"] == []
    assert {tuple(st["span"]) for st in t["strokes"]} == {(i, i + 1) for i in range(len(COMMON))}     # every one drawn
    assert all(math.isfinite(v) for st in t["strokes"] for q in st["points"] for v in q)


def test_relations_and_arrows_sit_on_one_axis():
    """=, <, ≤, →, ≠, ∈ and ⊆ are centred on Hershey's math axis, so that x ≤ y = z → w lines up."""
    def centre(ch):
        ys = [q[1] for st in font.typeset(ch, 21)["strokes"] for q in st["points"]]
        return (min(ys) + max(ys)) / 2
    eq = centre("=")
    for ch in "<→↔⇒≠∈∉⊂∪∩∧∨≡≃":
        assert centre(ch) == pytest.approx(eq, abs=1.6), ch


def test_a_figure_s_labels_are_drawn_as_recorded():
    """A figure's labels are drawn as the golden records them. The layout moved from stevindraw (numpy) to stevindraw_font (standard
    library) without moving a label's ink; the golden was regenerated when ≤ ≥ → ≠ ≈ × moved onto the math axis
    and ∈ ⊂ ⊆ ∪ ∩ grew to operator size for the text tool, and its \\sqrt and \\frac labels when a fraction and a root
    were laid out in two dimensions."""
    for s, want in json.loads(GOLDEN.read_text()).items():
        polys, w = font.layout(s, 10.0)
        got = {"w": round(w, 4), "polys": [[[round(x, 4), round(y, 4)] for x, y in p] for p in polys]}
        assert got == want, s


def test_every_inked_character_has_a_span_and_spaces_have_none():
    t = font.typeset("ab c", 20)
    spans = {tuple(st["span"]) for st in t["strokes"]}
    assert spans == {(0, 1), (1, 2), (3, 4)}
    assert sorted({st["g"] for st in t["strokes"]}) == [0, 1, 3]       # the space is glyph 2, with no stroke
    assert all(st["line"] == 0 for st in t["strokes"])


def test_glyphs_sit_on_the_base_line_inside_the_box():
    size = 20
    t = font.typeset("Hxy", size)
    ys = [q[1] for st in t["strokes"] for q in st["points"]]
    xs = [q[0] for st in t["strokes"] for q in st["points"]]
    base = font.ASCENT * size
    assert all(math.isfinite(v) for v in xs + ys)
    h = [q[1] for st in t["strokes"] if st["span"] == [0, 1] for q in st["points"]]
    assert min(h) == pytest.approx(base - size, abs=0.05) and max(h) == pytest.approx(base, abs=0.05)   # H: cap line to base line
    assert 0 <= min(xs) and max(xs) <= t["width"] and 0 <= min(ys) and max(ys) <= t["height"]


def test_a_newline_starts_a_line_below():
    t = font.typeset("a\nb", 20)
    assert t["lines"] == 2
    a = [q for st in t["strokes"] if st["line"] == 0 for q in st["points"]]
    b = [q for st in t["strokes"] if st["line"] == 1 for q in st["points"]]
    assert max(q[1] for q in b) - max(q[1] for q in a) == pytest.approx(font.LINE * 20, abs=0.5)    # base line to base line
    assert min(q[0] for q in b) == pytest.approx(min(q[0] for q in a), abs=3)          # both from the left end
    assert {tuple(st["span"]) for st in t["strokes"] if st["line"] == 1} == {(2, 3)}


def test_a_character_with_no_glyph_is_a_box_and_listed():
    t = font.typeset("a☃b", 20)
    assert t["missing"] == ["☃"]
    box = [st for st in t["strokes"] if st["span"] == [1, 2]]
    assert len(box) == 1 and box[0]["points"][0] == box[0]["points"][-1]          # one closed stroke


def test_unicode_mathematics_and_pasted_latex_draw_as_glyphs():
    t = font.typeset("∀ε, \\forall x ∈ A", 20)
    assert t["missing"] == []
    spans = {tuple(st["span"]) for st in t["strokes"]}
    assert (4, 11) in spans                                   # \forall drawn as one glyph from seven characters


def test_the_latex_agents_write_draws_without_a_box():
    """Recorded typed texts that once drew a box: \\mathbb, \\mathbf, \\varepsilon, \\pmod, \\widehat, \\iff, \\ne,
    \\big, \\begin, é and ö each have a glyph. Every source is from recorded pages."""
    for src in ("Let $f_n, f : X \\to \\mathbb{R}$ for $n \\ge 1$ and $\\varepsilon > 0$.",
                "$6u \\equiv 1 \\pmod{12}$ and $x \\ne y$, $|x| = 0 \\iff x = 0$",
                "$\\mathbf W^\\top\\mathbf W=d\\mathbf I$, $\\mathcal{O}(\\boldsymbol{x})$, $\\big(\\widehat{h}\\big)$",
                "$\\widetilde{A} \\overline{z} \\vec F \\hat x \\dot y \\underbrace{a+b}_{n}$, $\\mathbb{1} \\mathbb{K}$",
                "$\\begin{pmatrix} a & b \\\\ c & d \\end{pmatrix}$ $\\left. f \\right|_{0}$ $\\operatorname*{argmax}$",
                "Fréchet, Hölder, Poincaré, §2, $\\S 3$, `E →L[𝕜] F`"):
        assert font.typeset(src, 20)["missing"] == [], src


def test_blackboard_bold_and_font_commands():
    bb = font.typeset("$\\mathbb{R}$", 20)
    assert bb["missing"] == [] and {tuple(st["span"]) for st in bb["strokes"]} == {(1, 11)}     # one glyph, ℝ's
    assert len(bb["strokes"]) == len(font.typeset("ℝ", 20)["strokes"])
    assert len(font.typeset("$\\mathbb{E}$", 20)["strokes"]) == len(font.typeset("E", 20)["strokes"]) + 1   # any stem
    assert len(font.typeset("$\\mathbf{v}$", 20)["strokes"]) == len(font.typeset("v", 20)["strokes"])       # as it is
    assert font.typeset("S|", 20)["strokes"] == font.typeset("S|", 20)["strokes"]
    assert len(font.typeset("S", 20)["strokes"]) == 1 and len(font.typeset("|", 20)["strokes"]) == 1      # not § or ‖


def test_an_accent_sits_over_its_argument():
    for src, span in (("$\\hat{x}$", (1, 5)), ("$\\widehat{AB}$", (1, 9)), ("é", (0, 1)), ("$\\tilde n$", (1, 7))):
        t = font.typeset(src, 20)
        assert t["missing"] == []
        last = max(st["g"] for st in t["strokes"])                              # the accent is laid out after its body
        accent = [st for st in t["strokes"] if st["g"] == last]
        assert all(st["span"] == list(span) for st in accent), src
        top = min(q[1] for st in accent for q in st["points"])
        body = [q for st in t["strokes"] if st not in accent for q in st["points"]]
        assert max(q[1] for st in accent for q in st["points"]) < min(q[1] for q in body), src        # y down: above
        assert min(q[0] for q in body) - 2 < min(q[0] for st in accent for q in st["points"]), src
        assert top > -30
    wide = _ink(font.typeset("$\\widehat{ABC}$", 20), (1, 9))
    assert wide[1] - wide[0] > 2 * 20                                           # a wide hat spans its argument
    assert font.typeset("$\\pmod{n}$", 20)["width"] > font.typeset("(mod n)", 20)["width"] * 0.9


def test_sub_and_superscripts_are_small_and_offset():
    size = 20
    plain = font.typeset("2", size)["strokes"]
    sub = [st for st in font.typeset("x₂", size)["strokes"] if st["span"] == [1, 2]]
    sup = [st for st in font.typeset("x²", size)["strokes"] if st["span"] == [1, 2]]
    h = lambda sts: max(q[1] for s in sts for q in s["points"]) - min(q[1] for s in sts for q in s["points"])
    low = lambda sts: max(q[1] for s in sts for q in s["points"])
    assert h(sub) == pytest.approx(0.65 * h(plain), rel=0.02) and h(sup) == pytest.approx(0.65 * h(plain), rel=0.02)
    assert low(sub) > low(plain) > low(sup)                   # y down: the subscript lower, the superscript higher


def test_tex_holds_inside_dollars_and_not_outside():
    inside = font.typeset("$x^2$", 20)["strokes"]
    outside = font.typeset("x^2", 20)["strokes"]
    assert not any(st["span"] == [2, 3] for st in inside)     # ^ is markup inside $…$
    assert any(st["span"] == [1, 2] for st in outside)        # and a character outside
    assert font.typeset("$a\nb$", 20)["lines"] == 2           # a formula does not run over a line
    assert {tuple(st["span"]) for st in font.typeset("costs $5", 20)["strokes"]} >= {(6, 7)}     # a lone dollar is drawn


def _ink(t, span):
    pts = [q for st in t["strokes"] if st["span"] == list(span) for q in st["points"]]
    xs, ys = [q[0] for q in pts], [q[1] for q in pts]
    return min(xs), max(xs), min(ys), max(ys)


def test_a_fraction_sets_its_numerator_over_a_bar_over_its_denominator():
    """Typed `$\\frac{…}{2}$` draws the numerator above the denominator, never side by side."""
    src = "$\\frac{x+1}{2}$"
    t = font.typeset(src, 20)
    assert t["missing"] == []
    bar = [st for st in t["strokes"] if st["span"] == [1, 6]]                 # the bar is the command's glyph
    assert len(bar) == 1
    x0, x1, by, _ = _ink(t, (1, 6))
    num, den = _ink(t, (7, 8)), _ink(t, (12, 13))                              # x and 2
    assert num[3] < by < den[2]                                                # y down: x above the bar, 2 below
    assert x0 < num[0] and _ink(t, (9, 10))[1] < x1 and x0 < den[0] < den[1] < x1      # the bar spans both
    eq = _ink(font.typeset("$=$", 20), (1, 2))
    assert by == pytest.approx((eq[2] + eq[3]) / 2, abs=1.0)                 # on the math axis


def test_a_root_s_sign_covers_its_whole_argument():
    src = "$\\sqrt{\\frac{x^2+f(y)^2}{2}}$"
    t = font.typeset(src, 22)
    assert t["missing"] == []
    rx0, rx1, rtop, rbot = _ink(t, (1, 6))
    arg = [q for st in t["strokes"] if st["span"][0] >= 7 for q in st["points"]]
    assert rx1 > max(q[0] for q in arg) and rtop < min(q[1] for q in arg) and rbot > max(q[1] for q in arg)
    small = _ink(font.typeset("$\\sqrt{x}$", 22), (1, 6))
    assert rbot - rtop > 1.5 * (small[3] - small[2])                           # the sign grows with what is under it
    idx = font.typeset("$\\sqrt[3]{x}$", 22)
    assert _ink(idx, (7, 8))[1] < _ink(idx, (1, 6))[0] + 0.5 * (_ink(idx, (1, 6))[1] - _ink(idx, (1, 6))[0])   # 3 over the tick


def test_outside_dollars_frac_and_sqrt_stay_as_before():
    assert {tuple(st["span"]) for st in font.typeset("√2", 20)["strokes"]} == {(0, 1), (1, 2)}
    t = font.typeset("\\sqrt{x}", 20)
    assert (0, 5) in {tuple(st["span"]) for st in t["strokes"]} and (5, 6) in {tuple(st["span"]) for st in t["strokes"]}   # √ then {


def test_a_line_with_a_fraction_is_set_below_the_line_above_without_touching_it():
    t = font.typeset("abc\n$\\frac{\\frac{1}{x}}{y}$", 20)
    low = max(q[1] for st in t["strokes"] if st["line"] == 0 for q in st["points"])
    high = min(q[1] for st in t["strokes"] if st["line"] == 1 for q in st["points"])
    assert high > low
    assert font.typeset("a\nb", 20)["height"] == pytest.approx((font.ASCENT + 0.6 + font.LINE) * 20)   # plain lines as before
    assert font.typeset("$\\sqrt{\\frac{x^2}{2}}$", 20)["top"] < 0                                    # the box holds the ink


# ---- the event ----

def test_the_server_lays_it_out_and_ignores_strokes_a_client_sent():
    ev = typed.materialise(text(strokes=[{"points": [[0, 0], [1, 1]], "g": 0, "line": 0, "span": [0, 1]}]))
    assert len(ev["strokes"]) > 3 and ev["font"] == typed.FONT and ev["weight"] == typed.weight_of(18)
    xs = [q[0] for st in ev["strokes"] for q in st["points"]]
    assert min(xs) >= 100 and ev["box"]["x0"] == 100 and ev["box"]["y0"] == 200
    assert validate(ev) is None


@pytest.mark.parametrize("bad, why", [
    ({"source": ""}, "source"),
    ({"source": " \n "}, "source"),
    ({"source": "x" * 4001}, "source"),
    ({"x": "1"}, "x and y"),
    ({"y": float("inf")}, "NaN or Infinity"),            # refused before its shape is looked at
    ({"size": 2}, "size"),
    ({"size": True}, "size"),
    ({"colour": "purple"}, "colour"),
    ({"strokes": [{"points": [[0, 0]]}]}, "strokes"),
])
def test_a_malformed_text_is_refused(bad, why):
    assert why in (validate(text(**bad)) or "")


def test_the_fold_unpacks_tagged_strokes_in_the_pen_s_colour():
    st = fold(logged(text()))
    ids = [s["id"] for s in st["strokes"]]
    assert ids and all(i.startswith("t-1.") for i in ids)
    s0 = st["strokes"][0]
    assert s0["typed"] == "t-1" and s0["colour"] == "blue" and s0["width"] == "fine" and {"g", "line", "span"} <= set(s0)
    assert st["regions"] == [] and st["claims"] == []


def test_erase_restore_move_and_recolour_work_on_typed_ink():
    evs = logged(text())
    ids = [s["id"] for s in fold(evs)["strokes"]]
    few = ids[:2]
    st = fold(evs + [{"type": "erase", "id": "e-1", "strokeIds": few, "seq": 90}])
    assert not set(few) & {s["id"] for s in st["strokes"]} and len(st["strokes"]) == len(ids) - 2
    st = fold(evs + [{"type": "erase", "id": "e-1", "strokeIds": few, "seq": 90}, {"type": "restore", "id": "u-1", "strokeIds": few, "seq": 91}])
    assert len(st["strokes"]) == len(ids)
    x = fold(evs)["strokes"][0]["points"][0][0]
    st = fold(evs + [{"type": "move", "id": "m-1", "lassoId": "l-x", "strokeIds": ids, "dx": 30, "dy": 0, "seq": 92}])
    assert st["strokes"][0]["points"][0][0] == pytest.approx(x + 30)
    st = fold(evs + [{"type": "recolour", "id": "rc-1", "strokeIds": ids, "colour": "red", "seq": 93}])
    assert {s["colour"] for s in st["strokes"]} == {"red"}


def test_typing_into_a_read_region_makes_it_stale():
    lasso = {"type": "lasso", "id": "l-1", "board": "t", "page": "1", "author": "author1", "t0": 1100, "region": True,
             "polygon": [[0, 0], [400, 0], [400, 300], [0, 300]], "strokeIds": ["s-1"]}
    rec = {"type": "recognition", "id": "r-1", "lassoId": "l-1", "strokeIds": ["s-1"], "kind": "expression", "text": "x"}
    evs = logged(stroke(1, 50, 50, 80, 80), lasso, rec)
    assert fold(evs)["regions"][0]["state"] != "stale"
    st = fold(evs + [dict(typed.materialise(text(x=60.0, y=100.0)), seq=9, ts=2000)])
    assert st["regions"][0]["state"] == "stale"


# ---- through the socket ----

@pytest.fixture
def app(tmp_path):
    return make_app(pages_root=tmp_path, recogniser={})


async def test_the_sender_gets_the_laid_out_event_and_others_the_broadcast(aiohttp_client, app):
    client = await aiohttp_client(app)
    a = await client.ws_connect("/ws?board=t&page=1")
    b = await client.ws_connect("/ws?board=t&page=1")
    await a.receive_json(); await b.receive_json()
    await a.send_json(text())
    ack = await a.receive_json()
    assert ack["type"] == "ack" and ack["event"]["strokes"] and ack["event"]["seq"] == ack["seq"]
    got = await b.receive_json()
    assert got["type"] == "text" and got["strokes"] == ack["event"]["strokes"]
    state = await (await client.get("/api/pages/t/1")).json()
    assert len(state["strokes"]) == len(ack["event"]["strokes"]) and state["strokes"][0]["typed"] == "t-1"
    await a.close(); await b.close()


async def test_an_agent_may_not_type(aiohttp_client, app):
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    await ws.receive_json()
    await ws.send_json(text(author="genius"))
    while (msg := await ws.receive_json())["type"] == "margin":
        pass
    assert msg["type"] == "error" and "author's ink" in msg["reason"]
    await ws.close()


def test_the_fold_lists_typed_sources_while_their_ink_stands():
    evs = logged(text(), text(id="t-2", source="y", y=400.0))
    st = fold(evs)
    assert [(x["id"], x["source"]) for x in st["texts"]] == [("t-1", "x + 1 = 2"), ("t-2", "y")]
    gone = [s["id"] for s in st["strokes"] if s["typed"] == "t-2"]
    assert [x["id"] for x in fold(evs + [{"type": "erase", "id": "e-1", "strokeIds": gone, "seq": 90}])["texts"]] == ["t-1"]


# ---- reading typed ink ----

def strokes_of(st, tid="t-1"):
    return [s for s in st["strokes"] if s.get("typed") == tid]


def glyph_ids(st, g, tid="t-1"):
    return [s["id"] for s in strokes_of(st, tid) if s["g"] == g]


def entry(st, tid="t-1"):
    return next(t for t in st["texts"] if t["id"] == tid)


def test_a_fresh_text_is_intact_and_reads_as_typed():
    t = entry(fold(logged(text())))
    assert t["intact"] and t["current"] == "x + 1 = 2" and (t["dx"], t["dy"]) == (0, 0)


def test_erasing_whole_glyphs_keeps_it_intact_with_the_source_edited():
    evs = logged(text(source="x + 1 = 2"))
    st = fold(evs)
    plus = next(s["g"] for s in strokes_of(st) if s["span"] == [2, 3])
    one = next(s["g"] for s in strokes_of(st) if s["span"] == [4, 5])
    gone = glyph_ids(st, plus) + glyph_ids(st, one)
    t = entry(fold(evs + [{"type": "erase", "id": "e-1", "strokeIds": gone, "seq": 90}]))
    assert t["intact"] and t["current"] == "x = 2"           # one space left where "+ 1" was, not three


def test_a_glyph_partly_erased_or_part_of_a_text_moved_is_damaged():
    evs = logged(text(source="E x"))
    st = fold(evs)
    e_strokes = glyph_ids(st, 0)
    assert len(e_strokes) > 1                                 # E is several strokes
    assert not entry(fold(evs + [{"type": "erase", "id": "e-1", "strokeIds": e_strokes[:1], "seq": 90}]))["intact"]
    moved = fold(evs + [{"type": "move", "id": "m-1", "lassoId": "l", "strokeIds": e_strokes, "dx": 40, "dy": 0, "seq": 90}])
    assert not entry(moved)["intact"]


def test_a_text_moved_whole_or_split_between_lines_stays_intact():
    evs = logged(text(source="ab\ncd"))
    st = fold(evs)
    every = [s["id"] for s in strokes_of(st)]
    t = entry(fold(evs + [{"type": "move", "id": "m-1", "lassoId": "l", "strokeIds": every, "dx": 30, "dy": -5, "seq": 90}]))
    assert t["intact"] and (t["dx"], t["dy"]) == (30, -5)
    second = [s["id"] for s in strokes_of(st) if s["line"] == 1]          # insert space between the two lines
    assert entry(fold(evs + [{"type": "move", "id": "m-1", "lassoId": "l", "strokeIds": second, "dx": 0, "dy": 50, "seq": 90}]))["intact"]


def hand(i, x, y):
    return dict(stroke(i, x, y, x + 10, y + 10), seq=50 + i)


def test_a_lasso_of_intact_typed_text_reads_it_without_a_model():
    evs = logged(text(), text(id="t-2", source="y > 0", y=100.0))
    st = fold(evs)
    r = typed.lasso_reading(st, [s["id"] for s in st["strokes"]])
    assert r == {"text": "y > 0\nx + 1 = 2", "typed": ["t-2", "t-1"]}          # in reading order, top first


def test_after_a_glyph_is_erased_the_lasso_reads_the_edited_source():
    evs = logged(text())
    st = fold(evs)
    one = next(s["g"] for s in strokes_of(st) if s["span"] == [4, 5])
    st = fold(evs + [{"type": "erase", "id": "e-1", "strokeIds": glyph_ids(st, one), "seq": 90}])
    assert typed.lasso_reading(st, [s["id"] for s in st["strokes"]])["text"] == "x + = 2"


def test_handwriting_in_the_lasso_sends_it_to_the_reader_with_the_typed_text_as_known():
    evs = logged(text()) + [hand(1, 300, 210)]
    st = fold(evs)
    r = typed.lasso_reading(st, [s["id"] for s in st["strokes"]])
    assert "text" not in r and r["known"] == [{"textId": "t-1", "source": "x + 1 = 2"}]


def test_a_lasso_cutting_a_line_reads_it_as_ink():
    st = fold(logged(text()))
    half = [s["id"] for s in strokes_of(st)][:3]
    assert typed.lasso_reading(st, half) == {"known": []}


def test_a_damaged_text_is_ink_and_not_known():
    evs = logged(text(source="E x"))
    st = fold(evs)
    st = fold(evs + [{"type": "erase", "id": "e-1", "strokeIds": glyph_ids(st, 0)[:1], "seq": 90}])
    assert typed.lasso_reading(st, [s["id"] for s in st["strokes"]]) == {"known": []}


async def test_a_typed_lasso_is_read_by_the_server_with_no_recogniser(aiohttp_client, app):
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/ws?board=t&page=1")
    await ws.receive_json()
    await ws.send_json(text())
    ack = await ws.receive_json()
    ids = [f"t-1.{i}" for i in range(len(ack["event"]["strokes"]))]
    await ws.send_json({"type": "lasso", "id": "l-1", "board": "t", "page": "1", "author": "author1", "t0": 6000, "region": True,
                        "polygon": [[0, 0], [600, 0], [600, 400], [0, 400]], "strokeIds": ids})
    while (msg := await ws.receive_json())["type"] != "recognition":
        pass
    assert msg["model"] == "typed" and msg["text"] == "x + 1 = 2" and msg["lassoId"] == "l-1" and msg["seconds"] == 0
    state = await (await client.get("/api/pages/t/1")).json()
    assert state["regions"][0]["state"] != "recognising" and not state["regions"][0]["error"]
    await ws.close()


async def test_a_mixed_lasso_is_left_to_the_conjecturer_with_the_typed_text_known(aiohttp_client, app):
    """Handwriting is read by the Conjecturer from the image (no recogniser): the server writes no reading, the
    region waits for the page's driver, and the typed text held whole in it is what the driver passes on as exact."""
    import asyncio
    from server import typed as typed_mod
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/ws?board=t&page=1")
    await ws.receive_json()
    await ws.send_json(text())
    ack = await ws.receive_json()
    await ws.send_json(stroke(1, 300, 210, 310, 220))
    await ws.receive_json()
    ids = [f"t-1.{i}" for i in range(len(ack["event"]["strokes"]))] + ["s-1"]
    await ws.send_json({"type": "lasso", "id": "l-1", "board": "t", "page": "1", "author": "author1", "t0": 6000, "region": True,
                        "polygon": [[0, 0], [600, 0], [600, 400], [0, 400]], "strokeIds": ids})
    await asyncio.sleep(0.3)
    state = await (await client.get("/api/pages/t/1")).json()
    assert state["recognitions"] == [] and state["regions"][0]["state"] == "recognising"
    assert typed_mod.lasso_reading(state, ids)["known"] == [{"textId": "t-1", "source": "x + 1 = 2"}]
    await ws.close()


def test_the_conjecturer_reads_typed_text_without_an_image_and_asks_nothing():
    import asyncio
    from agents.conjecturer import Answers, read
    from agents.llm import FakeLLM
    from agents.ledger import Ledger

    class Bus:
        def __init__(self):
            self.events = []

        async def render(self, ids):
            raise AssertionError("typed text is not rendered for the model")

        async def append(self, ev):
            self.events.append(ev)
            return ev

    reply = json.dumps({"reading": "x+1=2 (misread)", "agrees_with_record": False, "disagreement": "a difference",
                        "claims": [{"short": "eq", "prose": "$x + 1 = 2$", "kind": "claim"}]})
    llm = FakeLLM([{"tag": "conjecturer", "match": "", "reply": reply}], Ledger())
    bus = Bus()
    rec = {"id": "r1", "strokeIds": ["t-1.0"], "text": "x + 1 = 2", "model": "typed", "kind": "expression"}
    asyncio.run(read(bus, llm, rec, [], Answers({}), log=lambda *_: None))
    assert [e["type"] for e in bus.events] == ["claim"] and bus.events[0]["reading"] == "x + 1 = 2"
    assert [(c["tag"], c["image"]) for c in llm.calls] == [("conjecturer", False)] and "exact" in llm.calls[0]["last"]


def test_the_conjecturer_is_told_which_parts_were_typed():
    import asyncio
    from agents.conjecturer import Answers, read
    from agents.llm import FakeLLM
    from agents.ledger import Ledger

    class Bus:
        events = []

        async def render(self, ids):
            return b"\x89PNG"

        async def append(self, ev):
            return ev

    reply = json.dumps({"reading": "x + 1 = 2, so x = 1", "agrees_with_record": True, "disagreement": None,
                        "claims": [{"short": "eq", "prose": "$x = 1$", "kind": "claim"}]})
    llm = FakeLLM([{"tag": "conjecturer", "match": "", "reply": reply}], Ledger())
    rec = {"id": "r1", "strokeIds": ["t-1.0", "s-1"], "text": "x + 1 = 2, so x = 1", "known": [{"textId": "t-1", "source": "x + 1 = 2"}]}
    asyncio.run(read(Bus(), llm, rec, [], Answers({}), log=lambda *_: None))
    assert llm.calls[0]["image"] and "typed by the mathematician" in llm.calls[0]["last"] and "- x + 1 = 2" in llm.calls[0]["last"]


async def test_a_typed_lasso_starts_one_driver_not_two(aiohttp_client, app):
    """The lasso and its reading both ask for the page's driver, and a typed reading is written at once: two
    drivers started 1 ms apart would have the Conjecturer write the row twice."""
    import asyncio
    spawned = []

    class FakeProc:
        returncode = None
        def terminate(self): self.returncode = -15
        async def wait(self): return self.returncode

    async def slow_spawn(app_, board, page, since):
        spawned.append((board, page))
        await asyncio.sleep(0.05)                       # a real spawn takes a while
        return FakeProc()

    app["autostart"] = True
    app["spawn_driver"] = slow_spawn
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/ws?board=t&page=1")
    await ws.receive_json()
    await ws.send_json(text())
    ack = await ws.receive_json()
    ids = [f"t-1.{i}" for i in range(len(ack["event"]["strokes"]))]
    await ws.send_json({"type": "lasso", "id": "l-1", "board": "t", "page": "1", "author": "author1", "t0": 6000, "region": True,
                        "polygon": [[0, 0], [600, 0], [600, 400], [0, 400]], "strokeIds": ids})
    while (await ws.receive_json())["type"] != "recognition":
        pass
    await asyncio.sleep(0.2)
    assert spawned == [("t", "1")]
    await ws.close()


async def test_a_typed_lasso_reaches_a_driver_already_running():
    """A typed lasso on a page whose driver is already running is read. The reading comes milliseconds after the lasso, so the
    region is read before the driver looks at it; a scan that skips it without marking the lasso seen takes the same
    lasso event again and again, never the reading behind it."""
    import asyncio
    import time
    from agents import driver

    class LoopBus:
        page, closed = "1", None
        def __init__(self): self.log = logged(text())
        async def state(self):
            await asyncio.sleep(0)                      # the real bus asks the server over HTTP
            return fold(self.log)
        async def append(self, ev):
            self.log.append(dict(ev, seq=len(self.log) + 1, ts=int(time.time() * 1000)))
        async def wait_for(self, pred, timeout):
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                for m in list(self.log):
                    if pred(m):
                        return m
                await asyncio.sleep(0.01)
            return None

    read = []

    async def read_lasso(ctx, rec, claims):
        read.append(rec["id"])
        return []
    bus = LoopBus()
    ids = [s["id"] for s in fold(bus.log)["strokes"]]
    ctx = {"bus": bus, "log": lambda *a: None, "budgets": {}, "llm_for": lambda role: None}
    orig, driver.read_lasso = driver.read_lasso, read_lasso
    try:
        loop = asyncio.create_task(driver.interactive_loop(ctx, [], idle=60, report={"claims": []}))
        await asyncio.sleep(0.1)                        # the driver is running when the lasso comes
        await bus.append({"type": "lasso", "id": "l-1", "board": "t", "page": "1", "author": "author1", "t0": 6000, "region": True,
                          "polygon": [[0, 0], [600, 0], [600, 400], [0, 400]], "strokeIds": ids})
        await bus.append({"type": "recognition", "id": "r-1", "board": "t", "page": "1", "author": "author1", "t0": 6001,
                          "lassoId": "l-1", "strokeIds": ids, "kind": "expression", "prompt": "typed", "text": "x + 1 = 2",
                          "model": "typed", "typed": ["t-1"]})
        for _ in range(200):
            if read:
                break
            await asyncio.sleep(0.01)
    finally:
        bus.log.append({"type": "closed", "reason": "test"})
        await asyncio.wait_for(loop, 5)
        driver.read_lasso = orig
    assert read == ["r-1"]


async def test_retyping_an_editing_note_s_text_reads_the_new_text_at_once(aiohttp_client, app):
    """The edit is the request (R-282): the server lassoes the new text as the mathematician's own and reads it, so
    that its note takes the old one's place without a forget or a lasso by hand. A text that held no editing note is
    only retyped."""
    import asyncio
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/ws?board=t&page=1")
    ag = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    await ws.receive_json(); await ag.receive_json()

    async def until(sock, pred, what="a message"):
        async def first():
            seen = []
            while not pred(msg := await sock.receive_json()):
                seen.append(msg.get("type"))
            return msg
        try:
            return await asyncio.wait_for(first(), 30)
        except TimeoutError:
            raise AssertionError(f"no {what} within 30 s") from None

    async def typed_note(tid, source, replaces=None, note=True):
        await ws.send_json(text(id=tid, source=source, **({"replaces": replaces} if replaces else {})))
        ack = await until(ws, lambda m: m["type"] == "ack" and m["id"] == tid, "the ack of the text")
        return [f"{tid}.{i}" for i in range(len(ack["event"]["strokes"]))]

    old = await typed_note("t-1", "Group d1 and c1.")
    await ws.send_json({"type": "lasso", "id": "l-1", "board": "t", "page": "1", "author": "author1", "t0": 6000, "region": True,
                        "polygon": [[0, 0], [900, 0], [900, 400], [0, 400]], "strokeIds": old})
    rec = await until(ws, lambda m: m["type"] == "recognition", "the first reading")
    await ag.send_json({"type": "claim", "id": "k-1", "board": "t", "page": "1", "author": "conjecturer", "t0": 6100, "strokeIds": old,
                        "recognitionId": rec["id"], "short": "group", "prose": "Group d1 and c1.", "kind": "note", "about": [], "editing": True})
    await until(ag, lambda m: m["type"] == "ack" and m["id"] == "k-1", "the ack of the note")
    await ws.send_json({"type": "erase", "id": "e-1", "board": "t", "page": "1", "author": "author1", "t0": 6200, "strokeIds": old})
    await until(ws, lambda m: m["type"] == "ack" and m["id"] == "e-1", "the ack of the erase")
    new = await typed_note("t-2", "Group d1 and c1, the radius first.", replaces="t-1")
    las = await until(ws, lambda m: m["type"] == "lasso", "the lasso of the new text")
    assert las["strokeIds"] == new and las["region"] and las["retyped"] == "t-2" and las["author"] == "author1"
    rec2 = await until(ws, lambda m: m["type"] == "recognition" and m.get("lassoId") == las["id"], "the new reading")
    assert rec2["text"] == "Group d1 and c1, the radius first." and rec2["model"] == "typed"
    # a text with no editing note on it is retyped and nothing more
    plain = await typed_note("t-3", "x + 1 = 2")
    await ws.send_json({"type": "erase", "id": "e-3", "board": "t", "page": "1", "author": "author1", "t0": 6300, "strokeIds": plain})
    await until(ws, lambda m: m["type"] == "ack" and m["id"] == "e-3")
    await typed_note("t-4", "x + 1 = 3", replaces="t-3")
    state = await (await client.get("/api/pages/t/1")).json()
    assert [r["lassoId"] for r in state["regions"]] == [las["id"]]
    await ws.close(); await ag.close()
