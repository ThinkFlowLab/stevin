"""/probe/ping and its hold: the page's drivers poll with ?hold=25 so that a poll lasts as long in real time as it
advances headless Chrome's virtual time (client/probe/drive.js, waitFor)."""
import time

from aiohttp.test_utils import make_mocked_request

from server import app as server_app


async def ping(query: str = "") -> tuple[str, float]:
    t0 = time.monotonic()
    resp = await server_app.probe_ping(make_mocked_request("GET", f"/probe/ping{query}"))
    return resp.text, time.monotonic() - t0


async def test_a_ping_with_a_hold_answers_that_much_later():
    text, took = await ping("?hold=60")
    assert text == "ok" and took >= 0.06, took


async def test_a_ping_without_a_hold_or_with_a_bad_one_answers_at_once():
    for query in ("", "?hold=0", "?hold=-5", "?hold=soon"):
        text, took = await ping(query)
        assert text == "ok" and took < 0.05, (query, took)


async def test_a_hold_is_capped(monkeypatch):
    monkeypatch.setattr(server_app, "PING_HOLD_MAX_MS", 30)
    text, took = await ping("?hold=100000")
    assert text == "ok" and 0.03 <= took < 1, took
