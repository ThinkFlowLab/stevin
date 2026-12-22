"""Typeset objects on the sheet (server/typeset.py): the event's shape, the fold with the eraser's masks, the reading of a
lasso, the drawing without a browser, the copy to another page and the socket."""

import io

import pytest
from PIL import Image

from server import copy as page_copy
from server import typed, typeset
from server.app import make_app
from server.report_figures import strokes_pdf
from server.store import fold, validate
from stevin_ink.render import render
from conftest import as_driver

SQUARE = "M0 0H1000V1000H0Z"                 # a unit square in glyph units, scaled to 20 px by its matrix


def obj(**kw):
    ev = {"type": "typeset", "id": "ty-1", "board": "t", "page": "1", "author": "author1", "t0": 5000, "x": 100.0, "y": 200.0,
          "size": 18, "colour": "blue", "source": "$x^2$", "engine": "mathjax-test",
          "outline": {"w": 40.0, "h": 20.0, "paths": [[SQUARE, 0.02, 0, 0, 0.02, 0, 0], [SQUARE, 0.02, 0, 0, 0.02, 20, 0]]}}
    ev.update(kw)
    return ev


def mask(i, target="ty-1", points=((105, 210), (115, 210)), width=6.0):
    return {"type": "mask", "id": f"mk-{i}", "board": "t", "page": "1", "author": "author1", "t0": 6000 + i, "target": target,
            "points": [list(p) for p in points], "width": width}


def logged(*evs):
    return [dict(typeset.materialise(ev) if ev["type"] == "typeset" else ev, seq=i + 1, ts=1000 + i) for i, ev in enumerate(evs)]


def stroke(i, x0, y0, x1, y1):
    return {"type": "stroke", "id": f"s-{i}", "board": "t", "page": "1", "author": "author1", "t0": 1000 + i, "tool": "pen",
            "colour": "graphite", "points": [[x0, y0, 0.5, 0, 0, 0], [x1, y1, 0.5, 0, 0, 16]]}


# ---- the event ----

def test_a_well_formed_object_and_mask_pass():
    assert validate(obj()) is None and validate(mask(1)) is None


@pytest.mark.parametrize("change, said", [
    ({"source": ""}, "source"),
    ({"engine": None}, "engine"),
    ({"size": 1000}, "size"),
    ({"colour": "purple"}, "colour"),
    ({"outline": {"w": 10, "h": 10, "paths": [["M0 0A5 5 0 0 1 10 10Z", 1, 0, 0, 1, 0, 0]]}}, "without arcs"),
    ({"outline": {"w": 10, "h": 10, "paths": [["M0 0L1 1Z", 1, 0, 0, 1, 0]]}}, "[d, a, b, c, d, e, f]"),
    ({"outline": {"w": 10, "h": 10, "paths": [["M0 0L1 1Z", 1, 0, 0, 1, 0, "0"]]}}, "[d, a, b, c, d, e, f]"),
    ({"outline": {"w": 1e9, "h": 10, "paths": []}}, "w and h"),
])
def test_a_malformed_object_is_refused_with_its_reason(change, said):
    assert said in (validate(obj(**change)) or "")


def test_a_malformed_mask_is_refused():
    assert "points" in validate(mask(1, points=()))
    assert "width" in validate(mask(1, width=0))
    assert "typeset object" in validate({**mask(1), "target": ""})


def test_the_server_logs_the_box_and_ignores_one_the_client_sent():
    got = typeset.materialise(obj(box={"x0": 0, "y0": 0, "x1": 1, "y1": 1}, masks=[{"id": "x"}]))
    assert got["box"] == {"x0": 100.0, "y0": 200.0, "x1": 140.0, "y1": 220.0} and "masks" not in got


# ---- the outline as polygons ----

def test_path_data_is_read_as_closed_contours():
    assert typeset.contours("M0 0H10V10H0Z") == [[(0, 0), (10, 0), (10, 10), (0, 10)]]
    assert typeset.contours("m0 0h10v10h-10z m20 0l5 5l-5 0z") == [[(0, 0), (10, 0), (10, 10), (0, 10)], [(20, 0), (25, 5), (20, 5)]]
    curve = typeset.contours("M0 0C0 10 10 10 10 0Z")[0]
    assert len(curve) == 1 + typeset.CURVE_STEPS and curve[-1] == (10, 0) and max(p[1] for p in curve) == pytest.approx(7.5)
    assert typeset.contours("M0 0L10 0L10 10ZL0 10L-5 5Z")[1][0] == (0, 0)     # drawing on after a close starts where it closed


def test_the_polygons_are_in_page_px_at_the_object_s_place():
    st = fold(logged(obj()))["strokes"][0]
    polys = typeset.polygons(st)
    assert polys[0] == [[100.0, 200.0], [120.0, 200.0], [120.0, 220.0], [100.0, 220.0]]
    assert polys[1][0] == [120.0, 200.0]


# ---- the fold ----

def test_the_fold_makes_one_stroke_whose_points_are_its_box():
    st = fold(logged(obj()))
    [s] = st["strokes"]
    assert s["typeset"] and s["source"] == "$x^2$" and s["masks"] == [] and s["colour"] == "blue"
    assert [p[:2] for p in s["points"]] == [[100.0, 200.0], [140.0, 200.0], [140.0, 220.0], [100.0, 220.0]]


def test_a_mask_stays_on_its_object_and_undo_takes_it_off_and_back():
    evs = logged(obj(), mask(1))
    [s] = fold(evs)["strokes"]
    assert s["masks"] == [{"id": "mk-1", "points": [[105.0, 210.0], [115.0, 210.0]], "width": 6.0}]
    evs += [{"type": "erase", "id": "e-1", "strokeIds": ["mk-1"], "seq": 90}]
    assert fold(evs)["strokes"][0]["masks"] == [] and len(fold(evs)["strokes"]) == 1
    evs += [{"type": "restore", "id": "u-1", "strokeIds": ["mk-1"], "seq": 91}]
    assert [m["id"] for m in fold(evs)["strokes"][0]["masks"]] == ["mk-1"]


def test_a_mask_goes_only_on_a_typeset_object_and_only_once():
    evs = logged(obj(), stroke(1, 0, 0, 10, 10), mask(1, target="s-1"), mask(2, target="nowhere"), mask(3), mask(3))
    st = fold(evs)
    assert [m["id"] for s in st["strokes"] for m in s.get("masks") or []] == ["mk-3"]


def test_a_move_takes_the_masks_with_the_object_and_a_restore_after_it_lands_where_it_now_is():
    evs = logged(obj(), mask(1), {"type": "erase", "id": "e-1", "strokeIds": ["mk-1"]},
                 {"type": "move", "id": "m-1", "strokeIds": ["ty-1"], "dx": 50, "dy": -100},
                 {"type": "restore", "id": "u-1", "strokeIds": ["mk-1"]}, mask(2, points=((155, 110),)))
    [s] = fold(evs)["strokes"]
    assert (s["x"], s["y"]) == (150.0, 100.0)
    assert [(m["id"], m["points"]) for m in s["masks"]] == [("mk-1", [[155.0, 110.0], [165.0, 110.0]]), ("mk-2", [[155.0, 110.0]])]
    assert typeset.polygons(s)[0][0] == [150.0, 100.0]


def test_an_object_erased_and_restored_keeps_its_masks():
    evs = logged(obj(), mask(1), {"type": "erase", "id": "e-1", "strokeIds": ["ty-1"]})
    assert fold(evs)["strokes"] == []
    evs += [{"type": "restore", "id": "u-1", "strokeIds": ["ty-1"], "seq": 90}]
    assert [m["id"] for m in fold(evs)["strokes"][0]["masks"]] == ["mk-1"]


# ---- reading a lasso ----

def test_a_lasso_of_untouched_objects_reads_their_sources_in_reading_order():
    st = fold(logged(obj(id="ty-2", y=300.0, source="b"), obj(source="a"), obj(id="ty-3", y=300.0, x=10.0, source="c")))
    got = typed.lasso_reading(st, ["ty-2", "ty-1", "ty-3"])
    assert got == {"text": "a\nc\nb", "typed": ["ty-1", "ty-3", "ty-2"]}


def test_an_object_the_eraser_touched_is_read_as_ink():
    st = fold(logged(obj(), mask(1)))
    assert typed.lasso_reading(st, ["ty-1"]) == {"known": []}


def test_an_object_beside_handwriting_is_known_and_the_whole_goes_to_the_reader():
    st = fold(logged(obj(), stroke(1, 300, 210, 310, 220)))
    assert typed.lasso_reading(st, ["ty-1", "s-1"]) == {"known": [{"textId": "ty-1", "source": "$x^2$"}]}


# ---- drawing without a browser ----

def pixels(strokes):
    png, tf = render(typeset.render_strokes(strokes), 20)
    img = Image.open(io.BytesIO(png)).convert("L")
    at = lambda x, y: img.getpixel((int((x - tf["x0"]) * tf["scale"]), int((y - tf["y0"]) * tf["scale"])))
    return at


def test_the_recogniser_s_image_fills_the_outline_and_clears_the_masks():
    whole = pixels(fold(logged(obj()))["strokes"])
    assert whole(110, 210) < 100 and whole(130, 210) < 100
    masked = pixels(fold(logged(obj(), mask(1, points=((110, 210),), width=8.0)))["strokes"])
    assert masked(110, 210) > 200 and masked(130, 210) < 100


def test_ink_written_over_an_object_stays_on_top_of_its_mask():
    strokes = fold(logged(obj(), mask(1, points=((110, 210),), width=8.0), stroke(1, 100, 210, 120, 210)))["strokes"]
    assert [s.get("typeset", False) for s in typeset.render_strokes(strokes)] == [True, False]
    assert pixels(strokes)(110, 210) < 100


def test_the_report_s_figure_fills_the_outline_by_the_even_odd_rule():
    s = fold(logged(obj(), mask(1)))["strokes"][0]
    pdf = strokes_pdf([{"colour": "blue", "points": s["points"], "fill": typeset.polygons(s), "clear": s["masks"]}])
    assert b" f*" in pdf and b"1 1 1 RG" in pdf


# ---- copied to another page ----

def test_an_object_is_copied_whole_with_its_masks():
    src = logged(obj(), mask(1), {"type": "claim", "id": "c1", "author": "server", "strokeIds": ["ty-1"], "short": "sq",
                                  "prose": "x squared", "kind": "claim"})
    n = iter(range(100))
    got = page_copy.plan(fold(src), src, fold([]), ["c1"], at=(10.0, 20.0), origin={"page": "1"}, new_id=lambda p: f"{p}-n{next(n)}")
    kinds = [e["type"] for e in got["events"]]
    assert kinds.count("typeset") == 1 and kinds.count("mask") == 1 and "stroke" not in kinds
    out = [{**(typeset.materialise(e) if e["type"] == "typeset" else e), "seq": i + 1} for i, e in enumerate(got["events"])]
    assert all(validate({"board": "t", "page": "2", **e}) is None for e in out)
    after = fold(out)
    [s] = after["strokes"]
    assert s["source"] == "$x^2$" and len(s["masks"]) == 1 and after["claims"][0]["strokeIds"] == [s["id"]]
    assert s["masks"][0]["points"][0][0] - s["x"] == pytest.approx(5.0)


# ---- through the socket ----

@pytest.fixture
def app(tmp_path):
    return make_app(pages_root=tmp_path, recogniser={})


async def test_the_sender_gets_the_logged_event_and_others_the_broadcast(aiohttp_client, app):
    client = await aiohttp_client(app)
    a = await client.ws_connect("/ws?board=t&page=1")
    b = await client.ws_connect("/ws?board=t&page=1")
    await a.receive_json(); await b.receive_json()
    await a.send_json(obj())
    ack = await a.receive_json()
    assert ack["type"] == "ack" and "event" not in ack            # the outline is not sent back to the page that sent it
    got = await b.receive_json()
    assert got["type"] == "typeset" and got["outline"] == obj()["outline"] and got["box"]["x1"] == 140.0
    await a.send_json(mask(1))
    assert (await a.receive_json())["type"] == "ack"
    while (got := await b.receive_json())["type"] != "mask":
        pass
    await a.send_json({"type": "erase", "id": "e-1", "board": "t", "page": "1", "author": "author1", "t0": 7000, "strokeIds": ["mk-1"]})
    await a.send_json({"type": "restore", "id": "u-1", "board": "t", "page": "1", "author": "author1", "t0": 7001, "strokeIds": ["mk-1"]})
    while (got := await b.receive_json())["type"] != "restore":
        pass
    assert [m["id"] for m in got["masks"]] == ["mk-1"] and got["masks"][0]["target"] == "ty-1"
    state = await (await client.get("/api/pages/t/1")).json()
    assert [m["id"] for m in state["strokes"][0]["masks"]] == ["mk-1"]
    await a.close(); await b.close()


async def test_a_mask_needs_a_typeset_object_on_the_page(aiohttp_client, app):
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/ws?board=t&page=1")
    await ws.receive_json()
    await ws.send_json(mask(1, target="ty-404"))
    while (msg := await ws.receive_json())["type"] == "margin":
        pass
    assert msg["type"] == "error" and "typeset object" in msg["reason"]
    await ws.close()


async def test_an_agent_may_not_typeset_on_the_sheet(aiohttp_client, app):
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    await ws.receive_json()
    await ws.send_json(obj(author="genius"))
    while (msg := await ws.receive_json())["type"] == "margin":
        pass
    assert msg["type"] == "error"
    await ws.close()


async def test_a_lasso_over_an_object_is_read_by_the_server(aiohttp_client, app):
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/ws?board=t&page=1")
    await ws.receive_json()
    await ws.send_json(obj())
    await ws.receive_json()
    await ws.send_json({"type": "lasso", "id": "l-1", "board": "t", "page": "1", "author": "author1", "t0": 6000, "region": True,
                        "polygon": [[0, 0], [600, 0], [600, 400], [0, 400]], "strokeIds": ["ty-1"]})
    while (msg := await ws.receive_json())["type"] != "recognition":
        pass
    assert (msg["model"], msg["text"], msg["typed"]) == ("typed", "$x^2$", ["ty-1"])
    await ws.close()


async def test_retyping_an_editing_note_typed_as_an_object_reads_the_new_object_at_once(aiohttp_client, app):
    """The text tool writes a typeset object; retyping an editing note's object reads the new one at once (R-282), as
    for the older glyph strokes: the server lassoes the object, its one stroke, as the mathematician's own."""
    import asyncio
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/ws?board=t&page=1")
    ag = await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    await ws.receive_json(); await ag.receive_json()

    async def until(sock, pred, what):
        async def first():
            while not pred(msg := await sock.receive_json()):
                pass
            return msg
        try:
            return await asyncio.wait_for(first(), 30)
        except TimeoutError:
            raise AssertionError(f"no {what} within 30 s") from None

    async def ack(ev):
        await ws.send_json(ev)
        await until(ws, lambda m: m["type"] == "ack" and m["id"] == ev["id"], f"the ack of {ev['id']}")

    await ack(obj(id="ty-1", source="Group d1 and c1."))
    await ack({"type": "lasso", "id": "l-1", "board": "t", "page": "1", "author": "author1", "t0": 6000, "region": True,
               "polygon": [[0, 0], [600, 0], [600, 400], [0, 400]], "strokeIds": ["ty-1"]})
    rec = await until(ws, lambda m: m["type"] == "recognition", "the first reading")
    await ag.send_json({"type": "claim", "id": "k-1", "board": "t", "page": "1", "author": "conjecturer", "t0": 6100, "strokeIds": ["ty-1"],
                        "recognitionId": rec["id"], "short": "group", "prose": "Group d1 and c1.", "kind": "note", "about": [], "editing": True})
    await until(ag, lambda m: m["type"] == "ack" and m["id"] == "k-1", "the ack of the note")
    await ack({"type": "erase", "id": "e-1", "board": "t", "page": "1", "author": "author1", "t0": 6200, "strokeIds": ["ty-1"]})
    await ws.send_json(obj(id="ty-2", t0=6300, source="Group d1 and c1, the radius first.", replaces="ty-1"))
    las = await until(ws, lambda m: m["type"] == "lasso", "the lasso of the new object")
    assert (las["strokeIds"], las["region"], las["retyped"], las["author"]) == (["ty-2"], True, "ty-2", "author1")
    rec2 = await until(ws, lambda m: m["type"] == "recognition" and m.get("lassoId") == las["id"], "the new reading")
    assert (rec2["text"], rec2["model"]) == ("Group d1 and c1, the radius first.", "typed")
    # an object that held no editing note is retyped and nothing more
    await ack(obj(id="ty-3", t0=6400, source="$x + 1 = 2$", y=600.0))
    await ack({"type": "erase", "id": "e-3", "board": "t", "page": "1", "author": "author1", "t0": 6500, "strokeIds": ["ty-3"]})
    await ack(obj(id="ty-4", t0=6600, source="$x + 1 = 3$", y=600.0, replaces="ty-3"))
    state = await (await client.get("/api/pages/t/1")).json()
    assert [r["lassoId"] for r in state["regions"]] == [las["id"]]          # the old ink went with its erase
    await ws.close(); await ag.close()


# ---- an outline no renderer can draw is refused, and skipped if a log holds one ----

def test_an_outline_with_a_number_out_of_range_or_outside_its_box_is_refused():
    assert "not finite" in validate(obj(outline={"w": 40.0, "h": 20.0, "paths": [["M1e999 0L10 10L0 10Z", 1, 0, 0, 1, 0, 0]]}))
    assert "outside its box" in validate(obj(outline={"w": 40.0, "h": 20.0, "paths": [[SQUARE, 1e300, 0, 0, 0.02, 0, 0]]}))
    assert "outside its box" in validate(obj(outline={"w": 40.0, "h": 20.0, "paths": [[SQUARE, 0.02, 0, 0, 0.02, 500, 0]]}))
    assert "1 to" in validate(obj(outline={"w": 40.0, "h": 20.0, "paths": []}))


def test_an_outline_is_kept_in_proportion_to_its_source():
    many = {"w": 40.0, "h": 20.0, "paths": [[SQUARE, 0.02, 0, 0, 0.02, 0, 0]] * 1000}
    assert "per character" in validate(obj(outline=many))
    assert validate(obj(outline=many, source="x" * 50)) is None


def test_the_log_keeps_only_what_an_outline_is():
    got = typeset.materialise(obj(outline={**obj()["outline"], "base": 15.0, "glyphs": "x" * 1000}))
    assert sorted(got["outline"]) == ["base", "h", "paths", "w"]


def test_a_page_with_an_undrawable_object_in_its_log_still_renders_the_rest():
    bad = {**fold(logged(obj()))["strokes"][0], "id": "ty-bad", "outline": {"w": 40, "h": 20, "paths": [[SQUARE, 1e308, 0, 0, 1e308, 0, 0]]}}
    good = fold(logged(obj(id="ty-2", x=300.0)))["strokes"][0]
    assert [s["id"] for s in typeset.render_strokes([bad, good])] == ["ty-2"]
    render(typeset.render_strokes([bad, good, stroke(1, 0, 0, 10, 10)]), 20)


# ---- what the agents are given as exact is what the page shows ----

def test_an_object_written_over_is_read_as_ink():
    st = fold(logged(obj(), stroke(1, 105, 205, 135, 215)))
    assert typed.lasso_reading(st, ["ty-1", "s-1"]) == {"known": []}
    assert typed.lasso_reading(st, ["ty-1"]) == {"known": []}      # the ink on it is outside the lasso, but on it


def test_a_mask_that_takes_nothing_leaves_the_object_exact():
    near = mask(1, points=((100, 250), (140, 250)), width=6.0)    # under the box's lower edge, by the eraser's radius
    st = fold(logged(obj(), near))
    assert len(st["strokes"][0]["masks"]) == 1
    assert typed.lasso_reading(st, ["ty-1"]) == {"text": "$x^2$", "typed": ["ty-1"]}


# ---- readers of the record ----

def test_the_timeline_says_what_was_typed_and_that_some_was_erased():
    from server.timeline import timeline
    text = timeline(logged(obj(), mask(1)))
    assert "typed: $x^2$" in text and "erased part of typed text" in text and "M0 0H1000" not in text


def test_the_chairs_copy_of_the_log_drops_the_outline():
    from agents.records_copy import reduce
    got = reduce(logged(obj())[0])
    assert got["source"] == "$x^2$" and got["outline"] == {"w": 40.0, "h": 20.0, "paths": 2}


def test_a_program_reading_the_changes_gets_the_source_and_not_the_masks(tmp_path):
    from server.external import changes
    from server.store import PageStore
    store = PageStore(tmp_path, "t", "1")
    for ev in [typeset.materialise(obj()), mask(1)]:
        store.append(ev)
    got = changes(store, 0)["events"]
    assert [(e["type"], e.get("source")) for e in got] == [("typeset", "$x^2$")]
