"""/probe/ping and its hold: the page's drivers poll with ?hold=25 so that a poll lasts as long in real time as it
advances headless Chrome's virtual time (client/probe/drive.js, waitFor). The tests read the wait the handler asks
for, not a clock, so that a busy machine cannot fail them."""
import pytest
from aiohttp.test_utils import make_mocked_request

from server import app as server_app


async def ping(query: str = "") -> tuple[str, list[float]]:
    """The answer's text and every wait the handler asked for, in seconds."""
    waits: list[float] = []

    async def sleep(seconds):
        waits.append(seconds)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(server_app.asyncio, "sleep", sleep)
        resp = await server_app.probe_ping(make_mocked_request("GET", f"/probe/ping{query}"))
    return resp.text, waits


async def test_a_ping_with_a_hold_answers_that_much_later():
    assert await ping("?hold=60") == ("ok", [0.06])


async def test_a_ping_without_a_hold_or_with_a_bad_one_answers_at_once():
    for query in ("", "?hold=0", "?hold=-5", "?hold=soon"):
        assert await ping(query) == ("ok", []), query


async def test_a_hold_is_capped(monkeypatch):
    monkeypatch.setattr(server_app, "PING_HOLD_MAX_MS", 30)
    assert await ping("?hold=100000") == ("ok", [0.03])
