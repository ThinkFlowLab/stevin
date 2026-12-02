"""A page's film (server/capture.py): what the log lacks is kept beside it, and nothing changes when it is off."""

import json

from server import capture


def test_off_nothing_is_written(tmp_path):
    capture.note(tmp_path, "b", "1", "server", {"type": "ticker"})
    assert not capture.path(tmp_path, "b", "1").exists()


def test_on_a_line_with_the_time_and_off_stops_it(tmp_path):
    capture.switch(tmp_path, "b", "1", True, {"commit": "abc"})
    capture.note(tmp_path, "b", "1", "server", {"type": "ticker", "in": 3})
    capture.switch(tmp_path, "b", "1", False, {"commit": "abc", "at": "off"})
    capture.note(tmp_path, "b", "1", "server", {"type": "ticker", "in": 4})
    lines = [json.loads(x) for x in capture.path(tmp_path, "b", "1").read_text().splitlines()]
    assert [x["kind"] for x in lines] == ["manifest", "server", "manifest"] and lines[1]["ts"] > 0 and lines[1]["body"]["in"] == 3


def test_what_counts_as_unlogged():
    assert capture.unlogged({"type": "ticker", "seq": 3}) and capture.unlogged({"type": "hold"})
    assert not capture.unlogged({"type": "stroke", "seq": 3})


async def test_a_broadcast_notes_what_no_log_holds(tmp_path):
    from server import app
    pages = app.Pages(tmp_path)
    capture.switch(tmp_path, "b", "1", True)
    await app.broadcast(pages, "b", "1", {"type": "ticker", "in": 3})
    await app.broadcast(pages, "b", "1", {"type": "margin", "seq": 4})
    await app.broadcast(pages, "b", "1", {"type": "stroke", "seq": 5})
    lines = [json.loads(x) for x in capture.path(tmp_path, "b", "1").read_text().splitlines()]
    assert [x["body"]["type"] for x in lines] == ["ticker"]


def test_a_capture_is_not_a_page(tmp_path):
    from server import app
    capture.switch(tmp_path, "b", "1", True, {"commit": "abc"})
    (tmp_path / "b" / "1.jsonl").write_text("")
    assert app.Pages(tmp_path).page_names("b") == ["1"]
