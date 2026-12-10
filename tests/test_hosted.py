"""A hosted installation: the welcome page's list of boards, who works here, and the socket's two checks
(the agents' socket only from this machine, a browser's only from the public page)."""

import os
import time

import aiohttp
import pytest

import server.app as sa
from server.app import make_app
from conftest import as_driver


def app_at(tmp_path, **instance):
    app = make_app(pages_root=tmp_path, recogniser={}, kernel_url="http://127.0.0.1:1")
    app["instance"] = instance
    return app


def board(root, name, pages, age_s=0):
    d = root / name
    d.mkdir()
    for p in pages:
        (d / f"{p}.jsonl").write_text("")
        t = time.time() - age_s - (0 if p == pages[-1] else 60)
        os.utime(d / f"{p}.jsonl", (t, t))


async def test_boards_newest_first_and_no_junk(aiohttp_client, tmp_path):
    board(tmp_path, "old", ["1"], age_s=3600)
    board(tmp_path, "new", ["1", "2", "3"])
    (tmp_path / ".trash").mkdir()
    (tmp_path / "--help").mkdir()          # a directory without a page (a mistyped command once made one) is not a board
    (tmp_path / "lessons.jsonl").write_text("")
    client = await aiohttp_client(app_at(tmp_path, author="user2"))
    d = await (await client.get("/api/boards")).json()
    assert [b["board"] for b in d["boards"]] == ["new", "old"]
    new = d["boards"][0]
    assert new["pages"] == 3 and new["latest"] == "3" and d["author"] == "user2"


async def test_boards_empty_root(aiohttp_client, tmp_path):
    client = await aiohttp_client(app_at(tmp_path / "none"))
    assert (await (await client.get("/api/boards")).json())["boards"] == []


async def test_me_and_welcome_or_page(aiohttp_client, tmp_path):
    client = await aiohttp_client(app_at(tmp_path, author="farzad"))
    assert (await (await client.get("/api/me")).json()) == {"author": "farzad"}
    welcome = await (await client.get("/")).text()
    page = await (await client.get("/?board=t&page=1")).text()
    assert 'href="about"' in welcome                                     # relative: the front serves it under /<name>/
    assert 'id="toolbar"' in page and "All data" not in page and 'id="about-open" href="about"' in page


async def test_the_notice_is_the_operator_s_file_read_at_each_visit(aiohttp_client, tmp_path):
    """R-117: the operator's own HTML fragment, as written, and again after an edit without a restart."""
    notice = tmp_path / "notice.html"
    notice.write_text("<strong>All data</strong> is seen by Ada Lovelace.")
    client = await aiohttp_client(app_at(tmp_path / "pages", author="user2", public_origin="https://front.example",
                                         notice=str(notice)))
    assert (await (await client.get("/api/boards")).json())["notice"] == "<strong>All data</strong> is seen by Ada Lovelace."
    notice.write_text("Nothing is kept.")
    assert (await (await client.get("/api/boards")).json())["notice"] == "Nothing is kept."
    notice.unlink()                                               # an unreadable file shows nothing, and the page still opens
    assert (await (await client.get("/api/boards")).json())["notice"] is None


async def test_without_a_notice_configured_no_notice_text_is_served_anywhere(aiohttp_client, tmp_path):
    """R-117: Stevin ships no notice's text; a hosted installation without one and a person's own show none."""
    for inst in ({"author": "user2", "public_origin": "https://front.example"}, {"author": "me"}):
        client = await aiohttp_client(app_at(tmp_path / inst["author"], **inst))
        assert (await (await client.get("/api/boards")).json())["notice"] is None
        welcome = await (await client.get("/")).text()
        assert '<div id="notice" role="note" hidden></div>' in welcome
        for word in ("All data", "visible to"):
            assert word not in welcome and word not in await (await client.get("/welcome.js")).text()


async def test_the_about_page_shows_the_acknowledgements_as_the_repository_has_them(aiohttp_client, tmp_path):
    app = app_at(tmp_path)
    app["commit"] = "0123456789ab"
    client = await aiohttp_client(app)
    r = await client.get("/about")
    text = await r.text()
    assert r.status == 200 and r.content_type == "text/html"
    assert "0123456789ab" in text and "<h1>Acknowledgements</h1>" in text
    assert '<a href="https://arxiv.org/abs/2609.35790">arXiv:2609.35790</a>' in text
    assert 'href="./"' in text                                    # back to the boards, under the same path


async def test_the_about_page_renders_no_markup_of_the_file_and_stands_without_it(aiohttp_client, tmp_path):
    ack = tmp_path / "ack.md"
    ack.write_text("# Thanks\n\n<script>alert(1)</script> and [x](javascript:alert(1))\n")
    app = app_at(tmp_path)
    app["acknowledgements"] = ack
    client = await aiohttp_client(app)
    text = await (await client.get("/about")).text()
    assert "<script>alert" not in text and "&lt;script&gt;" in text and 'href="javascript' not in text
    app2 = app_at(tmp_path / "y")
    app2["acknowledgements"] = tmp_path / "missing.md"
    client2 = await aiohttp_client(app2)
    r = await client2.get("/about")
    assert r.status == 200 and "no ACKNOWLEDGEMENTS.md" in await r.text()


async def test_agents_socket_only_from_this_machine(aiohttp_client, tmp_path, monkeypatch):
    client = await aiohttp_client(app_at(tmp_path))
    await (await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))).close()   # loopback: allowed
    monkeypatch.setattr(sa, "loopback_peer", lambda request: False)
    with pytest.raises(aiohttp.WSServerHandshakeError) as e:
        await client.ws_connect("/ws?board=t&page=1&author=agents", headers=as_driver(client))
    assert e.value.status == 403
    ws = await client.ws_connect("/ws?board=t&page=1")                     # a browser's socket from outside: fine
    assert (await ws.receive_json())["type"] == "hello"


async def test_foreign_origin_refused(aiohttp_client, tmp_path):
    client = await aiohttp_client(app_at(tmp_path, public_origin="https://stevin.example"))
    with pytest.raises(aiohttp.WSServerHandshakeError) as e:
        await client.ws_connect("/ws?board=t&page=1", origin="https://evil.example")
    assert e.value.status == 403
    ws = await client.ws_connect("/ws?board=t&page=1", origin="https://stevin.example",
                                 headers={"Host": "stevin.example"})        # through the front, which passes Host on
    assert (await ws.receive_json())["type"] == "hello"
    ws = await client.ws_connect("/ws?board=t&page=1")                     # no Origin: a program on this machine
    assert (await ws.receive_json())["type"] == "hello"


def test_public_leansearch_answers_read_as_our_own(monkeypatch):
    from search import client
    answer = [[{"result": {"module_name": ["Mathlib", "Algebra", "Group", "Defs"], "kind": "theorem", "name": ["add_comm"],
                           "signature": "(a b : G) : a + b = b + a", "informal_name": "Commutativity"}, "distance": 0.25},
               {"result": {"name": None}}]]
    hits = client.public_hits(answer)
    assert hits == [{"name": "add_comm", "kind": "theorem", "module": "Mathlib.Algebra.Group.Defs", "sig": "(a b : G) : a + b = b + a",
                     "informal_name": "Commutativity", "informal_description": None, "score": 0.75}]
    assert client.public_hits({"error": "x"}) == [] and client.public_hits([]) == []


async def test_public_leansearch_sends_keywords_only(monkeypatch):
    import json as _json
    from search import client
    sent = {}

    class FakeEgress:
        def get(self, path, params, timeout=150):
            sent.update(params)
            return {"status": 200, "body": _json.dumps([[{"result": {"name": ["Nat", "add_comm"]}, "distance": 0.1}]]).encode()}
    monkeypatch.setattr("corpus.egress.Egress", FakeEgress)
    d = await client.leansearch("For all $a, b \\in \\mathbb{N}$, addition is commutative", expect_rev="abc", k=5,
                                cfg={"url": "https://leansearch.net", "via": "egress"})
    assert [h["name"] for h in d["hits"]] == ["Nat.add_comm"] and d["public"]
    assert sent["service"] == "leansearch" and "$" not in sent["q"] and "mathbb" not in sent["q"] and "commutative" in sent["q"]


async def test_archive_moves_a_board_out_of_the_list_whole_and_restore_brings_it_back(aiohttp_client, tmp_path):
    board(tmp_path, "keep", ["1"])
    board(tmp_path, "old", ["1", "2"])
    client = await aiohttp_client(app_at(tmp_path))
    ws = await client.ws_connect("/ws?board=old&page=1")
    assert (await ws.receive_json())["type"] == "hello"
    r = await client.post("/api/boards/old/archive")
    assert r.status == 200
    aid = (await r.json())["archived"]
    assert aid.startswith("old@")
    assert (await ws.receive_json())["type"] == "closed", "an open page of the board is told"
    assert [b["board"] for b in (await (await client.get("/api/boards")).json())["boards"]] == ["keep"]
    arch = (await (await client.get("/api/boards?archived=1")).json())["archived"]
    assert [(b["id"], b["board"], b["pages"]) for b in arch] == [(aid, "old", 2)]
    assert (tmp_path / ".archive" / aid / "2.jsonl").exists(), "nothing deleted: kept for analysis"
    assert (await client.post("/api/boards/old/archive")).status == 404
    board(tmp_path, "old", ["1"])                          # a new board took the name meanwhile
    assert (await client.post(f"/api/archive/{aid}/restore")).status == 409
    await client.post("/api/boards/old/archive")
    r = await client.post(f"/api/archive/{aid}/restore")
    assert r.status == 200 and (tmp_path / "old" / "2.jsonl").exists()
    for bad in ("../x@20261009-120000", "old", "old@1"):
        assert (await client.post(f"/api/archive/{bad}/restore")).status in (400, 404, 405)
    assert (await client.post("/api/boards/.archive/archive")).status in (400, 404)
