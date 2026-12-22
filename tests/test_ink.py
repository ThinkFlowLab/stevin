"""The recognition library, stevin_ink (ink/): it imports with none of Stevin's packages, reads strokes and images
through a model endpoint, splits a reading into a profile's items, returns failures as values, and its mathematics
profile sends the texts the Conjecturer and the recogniser have always sent, byte for byte."""

import asyncio
import base64
import hashlib
import io
import json
import math
import os
import subprocess
import sys
from pathlib import Path

import pytest
from aiohttp import web
from PIL import Image

from stevin_ink import (MATHEMATICS, Context, Model, Profile, Reading, Row, items, joined, profiles, read,
                        read_items, reading_profile, render, strokes_of)
from stevin_ink import mathematics
from stevin_ink.prompts import LANGUAGE, PROMPTS, UNIFIED

ROOT = Path(__file__).resolve().parent.parent
INK = ROOT / "ink" / "src" / "stevin_ink"


def sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


# ---- standing alone ----

def test_the_library_imports_with_none_of_stevins_packages():
    """In a fresh interpreter whose path has the library's directory and the installed dependencies only (no
    checkout, no working directory), every module imports and none of Stevin's is loaded."""
    site = [p for p in sys.path if p.endswith("site-packages")]
    code = ("import sys, importlib, pkgutil; sys.path[:0] = %r\n"
            "import stevin_ink\n"
            "for m in pkgutil.iter_modules(stevin_ink.__path__): importlib.import_module('stevin_ink.' + m.name)\n"
            "assert stevin_ink.__file__.startswith(%r), stevin_ink.__file__\n"
            "own = {'agents', 'server', 'kernel', 'config', 'recog', 'corpus', 'sandbox', 'proxy', 'search', 'speech', 'mcpserver'}\n"
            "print(sorted(own & {n.split('.')[0] for n in sys.modules}))\n") % ([str(INK.parent), *site], str(INK))
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, cwd="/", env=env, timeout=60)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "[]"


def test_the_library_reads_no_environment_and_uses_nothing_posix_only():
    for f in INK.glob("*.py"):
        text = f.read_text()
        for bad in ("fcntl", "os.environ", "getenv", "tomllib", "endpoints.toml", "import server", "import agents",
                    "from server", "from agents", "from kernel", "from config", "from recog"):
            assert bad not in text, (f.name, bad)


def test_the_pyproject_names_two_dependencies():
    text = (ROOT / "ink" / "pyproject.toml").read_text()
    deps = text.split("dependencies = [", 1)[1].split("]", 1)[0]
    assert sorted(l.strip().strip('",').split(">")[0] for l in deps.splitlines() if l.strip()) == ["aiohttp", "pillow"]


# ---- the mathematics profile sends what Stevin sent ----

def test_the_mathematics_profile_s_texts_are_byte_identical_to_stevins():
    """The hashes were taken from the texts the Conjecturer and the recogniser sent before they moved here: the
    system prompt, the reading prompt, and the four user messages for the same inputs. The system prompt's is the one
    of 1.3.0, which adds the editing note (its CHANGELOG); a change to a text changes its hash here in the same commit."""
    assert sha(mathematics.CONJECTURER) == "dce5f0059f37e5c1318a1350d9bf2c3b5cdcb1489c4c56dc06e51cab9de6b0b2"
    assert sha(mathematics.READ_INK) == "f01f2a4f26299d12a7808d1d5a5530b829d76de435d52319bfdc7f3ba7f295df"
    assert sha(UNIFIED) == "fb7e34dc4c7cf2e060af58faca33e1ef1f49a2ebc17d00605306aa52af5c0427"
    assert MATHEMATICS.items is mathematics.CONJECTURER and MATHEMATICS.reading is UNIFIED
    from agents import prompts
    assert prompts.CONJECTURER is mathematics.CONJECTURER
    rows = [Row("c1", "one", "$1 > 0$"), Row(None, "noref", "p")]
    text = "Let $f(x) = x^2$\nDiagram: a box"
    ink = Reading(kind="expression", text=text)
    c = mathematics.compose
    assert sha(c(ink, Context(rows, ["∀ x"]), image=True)) == "90489b7a6d00171325fdc6e87adf0c17b94020fb6e119f5286e214477813f5ae"
    assert sha(c(ink, Context(rows, ["∀ x"]), image=False)) == "bdc4142fdacd6128a28abfe03d3f6b96f6d07fb4cb066bf996d451caeb8117e3"
    assert sha(c(Reading(kind="expression", text=text, exact=True), Context(rows, ["∀ x"]), image=True)) == \
        "ad16233fa955ed4c0868c2f38ceade8ac16b07abb4de40d1701fdbd5d1fbf6b5"
    assert sha(c(ink, Context(exact=["∀ x"]), image=True, settled="f or g")) == \
        "eb16b6887dae95120ed958933e807a7cdaa7a94a0a87eaea427d859598094ed2"
    assert sha(c(Reading.of_image(b"x"), Context(rows, ["x = 1"]), image=True)) == \
        "3da49653cd81e41b5c63d52896186dff581a0b430d78273fb50b982b889b5a4b"


def test_a_profile_lists_its_facts_for_a_chooser():
    (m,) = profiles()
    assert m == {"id": "mathematics", "label": "Mathematics", "description": MATHEMATICS.description,
                 "kinds": ["claim", "diagram", "example", "definition", "assumption", "question", "other", "note"]}
    assert [p["id"] for p in profiles(CHEMISTRY)] == ["mathematics", "chemistry"]


# ---- a fake endpoint ----

def png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (255, 255, 255)).save(buf, format="PNG")
    return buf.getvalue()


def jpeg_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (200, 10, 10)).save(buf, format="JPEG")
    return buf.getvalue()


@pytest.fixture
async def endpoint(aiohttp_server):
    """An OpenAI-compatible endpoint: answers each POST with the next of `replies` (a string, or a status) and keeps
    every request."""
    state = {"replies": [], "seen": []}

    async def chat(request):
        state["seen"].append({"headers": dict(request.headers), "body": await request.json()})
        r = state["replies"].pop(0) if state["replies"] else "plain"
        if isinstance(r, int):
            return web.Response(status=r, text="refused")
        if isinstance(r, float):                                   # a model that takes this long to answer
            await asyncio.sleep(r)
            r = "late"
        return web.json_response({"model": "served-m", "usage": {"prompt_tokens": 3},
                                  "choices": [{"message": {"content": r}}]})

    app = web.Application(client_max_size=20 * 2**20)
    app.router.add_post("/v1/chat/completions", chat)
    server = await aiohttp_server(app)
    state["url"] = str(server.make_url("/v1"))
    return state


def sent_image(req: dict) -> tuple[str, bytes]:
    part = req["body"]["messages"][-1]["content"][0]["image_url"]["url"]
    head, data = part.split(",", 1)
    return head, base64.b64decode(data)


def wave(sid, x0, y0, w, h, t0, n=30, full=True):
    pts = []
    for i in range(n):
        x = x0 + w * i / (n - 1)
        y = y0 + h * (0.5 + 0.5 * ((-1) ** i))
        pts.append([x, y, 0.6, 0, 0, i * 10] if full else [x, y])
    return {"id": sid, "pointerId": 1, "author": "a", "t0": t0, "points": pts} if full else {"points": pts}


# ---- read ----

async def test_read_on_strokes_sends_the_profile_s_prompt_and_the_rendered_ink(endpoint):
    endpoint["replies"] = ["Let $x$ be random\nDiagram: a circle"]
    model = Model(endpoint["url"] + "/", "k-1", "vision-m")          # a trailing slash or not
    r = await read(model, strokes=[wave("s-1", 0, 0, 120, 30, 0), wave("s-2", 140, 0, 60, 30, 400)])
    assert r.ok and r.kind == "expression" and r.ids == ["s-1", "s-2"] and r.rows == 1
    assert r.text == "Let $x$ be random" and r.description == "Diagram: a circle" and r.record == "Let $x$ be random\nDiagram: a circle"
    assert r.png == r.image and r.mime == "image/png" and r.transform["width"] > 0 and r.model == "served-m"
    (req,) = endpoint["seen"]
    assert req["headers"]["Authorization"] == "Bearer k-1"
    body = req["body"]
    assert sorted(body) == ["messages", "model", "temperature"] and body["model"] == "vision-m"     # nothing else by default
    assert body["messages"][0]["content"][1] == {"type": "text", "text": UNIFIED}
    head, img = sent_image(req)
    assert head == "data:image/png;base64" and img == r.image


async def test_short_strokes_from_another_canvas_are_filled_in(endpoint):
    endpoint["replies"] = ["x"]
    short = [wave(None, 0, 0, 300, 20, 0, full=False), {"points": [[x, 60 + 20 * (x % 20 == 0), 0.9] for x in range(0, 300, 10)]}]
    full = strokes_of(short)
    assert [s["id"] for s in full] == ["s0", "s1"] and full[0]["points"][0] == [0, 20.0, 0.5, 0, 0, 0]
    assert full[1]["points"][0] == [0, 80, 0.9, 0, 0, 0] and full[0]["t0"] == 0
    r = await read(Model(endpoint["url"], None, "m"), strokes=short)
    assert r.ok and r.kind == "group" and r.rows == 2 and "Authorization" not in endpoint["seen"][0]["headers"]


@pytest.mark.parametrize("bad", [[], [{"points": []}], [{"points": [[1]]}], [{"points": [["a", 2]]}], "strokes",
                                 [{"points": [[0, float("nan")]]}], [{"id": "a", "points": [[0, 0]]}, {"id": "a", "points": [[1, 1]]}]])
async def test_malformed_strokes_are_a_failure_value(bad):
    r = await read(Model("http://127.0.0.1:1/v1", None, "m"), strokes=bad)
    assert not r.ok and r.error


async def test_read_on_an_image_tells_png_from_jpeg_by_content_and_sends_it_as_it_is(endpoint):
    endpoint["replies"] = ["Diagram: a red square", "one line"]
    model = Model(endpoint["url"], "k", "m")
    jpg = jpeg_bytes()
    r = await read(model, image=jpg)
    assert r.ok and r.mime == "image/jpeg" and r.image == jpg and r.png is None and r.transform is None
    assert r.kind == "diagram" and r.text is None and r.description == "Diagram: a red square"
    assert sent_image(endpoint["seen"][0]) == ("data:image/jpeg;base64", jpg)
    png = png_bytes()
    r = await read(model, image=png)
    assert r.ok and r.png == png and r.kind == "expression" and sent_image(endpoint["seen"][1]) == ("data:image/png;base64", png)


async def test_an_image_too_large_or_of_no_known_kind_is_refused_without_a_call(endpoint):
    model = Model(endpoint["url"], "k", "m")
    big = png_bytes() + b"\0" * 2048
    r = await read(model, image=big, max_bytes=1024)
    assert not r.ok and "more than 1024" in r.error
    r = await read(model, image=b"GIF89a....")
    assert not r.ok and "neither PNG nor JPEG" in r.error
    r = await read(model, image=png_bytes(), strokes=[wave("s", 0, 0, 10, 10, 0)])
    assert not r.ok
    assert endpoint["seen"] == []


async def test_failures_come_back_as_values(endpoint):
    endpoint["replies"] = [503, 500, "   "]
    model = Model(endpoint["url"], "k", "m")
    r = await read(model, image=png_bytes())
    assert not r.ok and r.unreachable and "HTTP 503" in r.error
    r = await read(model, image=png_bytes())
    assert not r.ok and not r.unreachable and "HTTP 500" in r.error
    r = await read(model, image=png_bytes())
    assert not r.ok and r.error == "empty completion"
    nobody = await read(Model("http://127.0.0.1:9/v1", "k", "m", timeout=2), image=png_bytes())
    assert not nobody.ok and nobody.unreachable
    got = await items(nobody_model := Model("http://127.0.0.1:9/v1", "k", "m", timeout=2), Reading(text="x", kind="group"))
    assert not got.ok and got.error and got.why == got.error and nobody_model.trust_env is False


async def test_a_timeout_says_so_and_suggests_turning_reasoning_off(endpoint):
    endpoint["replies"] = [3.0]
    r = await read(Model(endpoint["url"], "k", "m", timeout=0.5), image=png_bytes())
    assert not r.ok and not r.unreachable
    assert "no answer within 0.5 s, the Model's timeout" in r.error
    assert "turn its reasoning off" in r.error and "longer timeout" in r.error


async def test_extra_fields_and_headers_are_opt_in_and_the_environment_s_proxy_is_not_read(endpoint, monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")          # a proxy that does not exist
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    endpoint["replies"] = ["x"]
    model = Model(endpoint["url"], "k", "m", body={"reasoning": {"enabled": False}}, headers={"X-App": "sd"})
    r = await read(model, image=png_bytes(), profile=Profile(**{**vars_of(MATHEMATICS), "reading_sampling": {
        "temperature": 0.1, "top_p": 0.9, "stream": True, "seed": 3}}))
    assert r.ok
    (req,) = endpoint["seen"]
    assert req["headers"]["X-App"] == "sd"
    assert sorted(req["body"]) == ["messages", "model", "reasoning", "temperature", "top_p"]


def vars_of(p: Profile) -> dict:
    return {f: getattr(p, f) for f in p.__dataclass_fields__}


# ---- items ----

CLAIMS = json.dumps({"reading": "Let $f(x) = x^2$. Then $f$ is convex.", "agrees_with_record": True, "disagreement": None,
                     "claims": [{"short": "F_def", "prose": "Let $f(x) = x^2$.", "kind": "claim", "defines": "f"},
                                {"short": "convex", "prose": "$f$ is convex.", "kind": "claim", "depends_on": ["F_def"]},
                                {"short": "hint", "prose": "use c1 here", "kind": "note", "about": ["c1", " "]},
                                {"short": "ask", "prose": "Find all $n$ with $n^2 = n$", "kind": "claim"}]})


async def test_items_with_the_mathematics_profile_give_the_rows_parse_claims_gives(endpoint):
    from agents.schemas import claims_of, parse_claims
    endpoint["replies"] = [CLAIMS]
    got = await items(Model(endpoint["url"], "k", "m"), Reading(kind="group", text="Let $f(x) = x^2$. Then $f$ is convex."),
                      context=Context([Row("c1", "one", "$1 > 0$")]))
    assert got.ok and got.reading.startswith("Let") and got.agrees and got.model == "served-m"
    assert [(i.kind, i.name) for i in got.items] == [("definition", "f-def"), ("claim", "convex"), ("note", "hint"), ("question", "ask")]
    assert got.items[0].fields["defines"] == "f" and got.items[2].fields["about"] == ["c1"]
    assert claims_of(got) == parse_claims(CLAIMS)
    (req,) = endpoint["seen"]
    msgs = req["body"]["messages"]
    assert msgs[0] == {"role": "system", "content": mathematics.CONJECTURER}
    # a reading kept as text alone: no image is needed and none is sent
    assert isinstance(msgs[1]["content"], str) and "- c1 (one): $1 > 0$" in msgs[1]["content"]
    assert req["body"]["temperature"] == 0.2


async def test_items_send_the_image_with_a_transcription_and_read_an_image_without_one(endpoint):
    endpoint["replies"] = [CLAIMS, CLAIMS]
    model = Model(endpoint["url"], "k", "m")
    png = png_bytes()
    await items(model, Reading(kind="group", text="x", image=png, mime="image/png"))
    assert sent_image(endpoint["seen"][0])[1] == png
    got = await items(model, Reading.of_image(png))
    assert got.ok and "There is no transcription" in endpoint["seen"][1]["body"]["messages"][1]["content"][1]["text"]
    none = await items(model, Reading())
    assert not none.ok and "nothing to read" in none.error and len(endpoint["seen"]) == 2


CHEMISTRY = Profile(
    id="chemistry", label="Chemistry", description="Reactions and compounds from handwritten notes",
    reading="Transcribe these handwritten chemistry notes exactly; formulas as plain text.",
    items='Split the notes into items. Reply with JSON only: {"reading": "...", "items": [{"kind": "reaction"|"compound", "text": "...", "name": "..."}]}',
    kinds=("reaction", "compound"))


async def test_a_profile_of_one_s_own_changes_what_is_sent_and_what_comes_back(endpoint):
    endpoint["replies"] = ["2 H2 + O2 -> 2 H2O",
                           json.dumps({"reading": "2 H2 + O2 -> 2 H2O", "items": [
                               {"kind": "reaction", "text": "2 H2 + O2 -> 2 H2O", "name": "water", "yield": "full"},
                               {"kind": "compound", "text": "H2O"}]})]
    model = Model(endpoint["url"], "k", "m")
    r = await read(model, image=png_bytes(), profile=CHEMISTRY)
    assert r.ok and r.text == "2 H2 + O2 -> 2 H2O"
    got = await items(model, r, profile=CHEMISTRY)
    assert got.ok and [(i.kind, i.name, i.text) for i in got.items] == [("reaction", "water", "2 H2 + O2 -> 2 H2O"), ("compound", None, "H2O")]
    assert got.items[0].fields == {"yield": "full"}
    first, second = endpoint["seen"]
    assert first["body"]["messages"][0]["content"][1]["text"] == CHEMISTRY.reading
    assert second["body"]["messages"][0] == {"role": "system", "content": CHEMISTRY.items}
    assert "Transcription of the ink (the record):\n2 H2 + O2 -> 2 H2O" in second["body"]["messages"][1]["content"][1]["text"]
    assert sent_image(second) == sent_image(first)                     # items_image: the image goes beside the transcription
    endpoint["replies"] = [json.dumps({"items": []})]
    await items(model, r, profile=Profile(**{**vars_of(CHEMISTRY), "items_image": False}))
    assert isinstance(endpoint["seen"][2]["body"]["messages"][1]["content"], str)


async def test_a_reply_not_of_the_profile_s_shape_is_asked_again_once_then_said(endpoint):
    endpoint["replies"] = [json.dumps({"items": [{"kind": "element", "text": "Fe"}]}), "no json at all"]
    said = []
    got = await items(Model(endpoint["url"], "k", "m"), Reading(text="Fe", kind="expression"), profile=CHEMISTRY, log=said.append)
    assert not got.ok and got.unparsed and "no JSON object" in got.unparsed and "required shape" in got.why
    assert "kind 'element' is not one of reaction, compound" in endpoint["seen"][1]["body"]["messages"][-1]["content"]
    assert len(said) == 2 and len(endpoint["seen"]) == 2


# ---- read_items: one call ----

WHEEL = json.dumps({"reading": "A drawing: a circle resting on a line, a point $P$ on it and its radius $r$.",
                    "agrees_with_record": True, "disagreement": None,
                    "claims": [{"short": "wheel", "prose": "A circle resting on a line, a point $P$ on it, radius $r$.",
                                "kind": "diagram"}]})


async def test_read_items_sends_stevins_one_call_with_the_image_read_would_send(endpoint):
    strokes = [wave("s-1", 0, 0, 120, 30, 0), wave("s-2", 140, 0, 60, 30, 400)]
    endpoint["replies"] = ["plain", CLAIMS, CLAIMS]
    model = Model(endpoint["url"], "k", "m")
    r = await read(model, strokes=strokes)
    await items(model, Reading.of_image(r.image), context=Context([Row("c1", "one", "$1 > 0$")]))  # Stevin's lasso
    found = await read_items(model, strokes=strokes, context=Context([Row("c1", "one", "$1 > 0$")]))
    by_hand, one_call = endpoint["seen"][1], endpoint["seen"][2]
    assert len(endpoint["seen"]) == 3                                    # one call, not two
    assert one_call["body"] == by_hand["body"]                           # the same bytes as items on the rendered image
    assert sent_image(one_call)[1] == r.image
    assert one_call["body"]["messages"][0] == {"role": "system", "content": mathematics.CONJECTURER}
    assert "There is no transcription" in one_call["body"]["messages"][1]["content"][1]["text"]
    assert found.ok and found.reading.startswith("Let") and [i.name for i in found.items][:2] == ["f-def", "convex"]
    ink = found.ink
    assert ink.ok and ink.image == r.image and ink.png == r.image and ink.ids == r.ids and ink.transform == r.transform
    assert ink.text == found.reading and ink.kind == "group" and ink.model == "served-m" and ink.usage == {"prompt_tokens": 3}


async def test_read_items_settles_the_kind_from_the_items_and_reads_an_image_as_it_is(endpoint):
    endpoint["replies"] = [WHEEL, json.dumps({"reading": "$x^2$", "claims": [{"short": "sq", "prose": "$x^2$", "kind": "other"}]}),
                           WHEEL]
    model = Model(endpoint["url"], "k", "m")
    jpeg = jpeg_bytes()
    wheel = await read_items(model, image=jpeg)
    assert wheel.ok and wheel.ink.kind == "diagram" and [i.kind for i in wheel.items] == ["diagram"]
    assert wheel.ink.mime == "image/jpeg" and wheel.ink.image == jpeg and wheel.ink.png is None
    assert sent_image(endpoint["seen"][0]) == ("data:image/jpeg;base64", jpeg)
    one = await read_items(model, image=png_bytes())
    assert one.ink.kind == "expression"
    told = await read_items(model, image=png_bytes(), kind="group")       # the caller's kind wins
    assert told.ink.kind == "group"


async def test_read_items_says_why_without_a_call_and_returns_a_failed_call_as_a_value(endpoint):
    model = Model(endpoint["url"], "k", "m")
    for got, why in [(await read_items(model), "strokes or an image"),
                     (await read_items(model, strokes=[{"points": []}]), "cannot be read"),
                     (await read_items(model, image=b"GIF89a"), "neither PNG nor JPEG"),
                     (await read_items(Model(endpoint["url"], "k", "m", vision=False), image=png_bytes()), "reads text only")]:
        assert not got.ok and why in got.error and got.ink is None
    assert endpoint["seen"] == []
    endpoint["replies"] = [500]
    failed = await read_items(model, image=png_bytes())
    assert not failed.ok and failed.error and failed.ink is not None and not failed.ink.ok and failed.ink.error == failed.why
    assert failed.ink.image == png_bytes()


# ---- language: only when asked ----

ZH = "\n\n" + LANGUAGE.format(language="Simplified Chinese")


async def test_a_language_is_added_to_every_prompt_only_when_one_is_given(endpoint):
    """With `language`, the reading prompt and the items' system message end with the sentence naming it (the retry
    keeps it); without one, or with a blank one, what is sent is what was sent before the parameter existed."""
    endpoint["replies"] = ["plain", "plain", "plain", "no json", CLAIMS, CLAIMS, CLAIMS]
    model = Model(endpoint["url"], "k", "m")
    await read(model, image=png_bytes())
    await read(model, image=png_bytes(), language="  ")
    await read(model, image=png_bytes(), language="Simplified Chinese")
    await items(model, Reading(text="x", kind="expression"), language="Simplified Chinese", log=lambda _: None)
    await read_items(model, image=png_bytes())
    await read_items(model, image=png_bytes(), language="Simplified Chinese")
    seen = [r["body"]["messages"] for r in endpoint["seen"]]
    assert seen[0][0]["content"][1]["text"] == UNIFIED and seen[1] == seen[0]
    assert seen[2][0]["content"][1]["text"] == UNIFIED + ZH
    assert seen[3][0] == {"role": "system", "content": mathematics.CONJECTURER + ZH}
    assert seen[4][0] == seen[3][0] and len(seen[4]) == 4                     # the retry keeps it
    assert seen[5][0] == {"role": "system", "content": mathematics.CONJECTURER}
    assert seen[6][0] == {"role": "system", "content": mathematics.CONJECTURER + ZH} and seen[6][1:] == seen[5][1:]
    assert "Simplified Chinese" in ZH and "never translate" in ZH


# ---- filled shapes (README, *Filled shapes*) ----

def circle(cx, cy, r, n=64):
    return [[cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)] for i in range(n)]


def ring(**more):
    return {"points": [[60, 60], [140, 140]], "fill": [circle(100, 100, 40), circle(100, 100, 25)], **more}


def pixel_of(png: bytes, transform: dict):
    img = Image.open(io.BytesIO(png)).convert("L")
    return lambda x, y: img.getpixel((int((x - transform["x0"]) * transform["scale"]), int((y - transform["y0"]) * transform["scale"])))


def test_the_readmes_ring_is_filled_by_the_even_odd_rule_and_cut_by_its_clear_line():
    png, tf = render([ring(clear=[{"points": [[100, 50], [100, 150]], "width": 6}])])
    at = pixel_of(png, tf)
    assert tf == {"x0": 48.0, "y0": 48.0, "scale": 1.0, "width": 104, "height": 104}
    assert at(132, 100) < 50 and at(68, 100) < 50               # the ring is inked
    assert at(100, 100) > 200                                    # the hole, inside both polygons, is not
    assert at(100, 68) > 200 and at(100, 132) > 200              # the clear line's gap
    assert at(65, 65) > 200                                      # outside the outer contour


def test_a_polygon_of_fewer_than_three_points_is_skipped():
    png, tf = render([{"points": [[60, 60], [140, 140]], "fill": [[[70, 70], [130, 130]], circle(100, 100, 25)]}])
    at = pixel_of(png, tf)
    assert at(100, 100) < 50 and at(70, 100) > 200               # the disc is drawn; the two points draw nothing


def test_a_clear_line_takes_out_its_own_shapes_fill_only():
    pen = {"points": [[50, 100, 0.5], [150, 100, 0.5]]}          # a pen stroke across the ring, under the clear line
    clear = [{"points": [[132, 90], [132, 110]], "width": 8}]
    for order in ([pen, ring(clear=clear)], [ring(clear=clear), pen]):
        at = pixel_of(*render(order))
        assert at(132, 100) < 50, "the pen's ink under the clear line stays"
        assert at(132, 94) > 200, "the ring's fill under it goes"


def test_a_filled_shapes_points_give_the_image_its_box_and_read_keeps_fill_and_clear():
    png, tf = render([{"points": [[80, 80], [120, 120]], "fill": [circle(100, 100, 40)]}])
    assert (tf["x0"], tf["y0"]) == (68.0, 68.0) and tf["scale"] == 1.2                # its box and margin; 48 / 40 high
    assert (tf["width"], tf["height"]) == (round(64 * 1.2), round(64 * 1.2))          # 40 + 2 · 12 page pixels
    s = ring(clear=[{"points": [[100, 50]], "width": 6}])
    (kept,) = strokes_of([s])
    assert kept["fill"] == s["fill"] and kept["clear"] == s["clear"]


async def test_reading_profile_picks_another_prompt_and_its_split():
    p = reading_profile("group")
    assert p.reading == PROMPTS["group"] and p.items is MATHEMATICS.items
    assert p.split("a\n$x^2$")["latex"] == "$x^2$"
    with pytest.raises(ValueError):
        reading_profile("scribble")
    assert joined("a", None) == "a" and joined(None, "Diagram: b") == "Diagram: b"
