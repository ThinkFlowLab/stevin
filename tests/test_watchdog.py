"""tests/watchdog.py: a test that does not end is interrupted and names itself."""

import asyncio

import pytest

from tests import watchdog


def test_a_test_that_waits_for_ever_is_interrupted_with_its_name_and_where_its_tasks_wait():
    """A fast suite that hangs on one test otherwise runs into its wall clock after ten minutes and names nothing."""
    async def never_set():
        await asyncio.Event().wait()

    async def main():
        await asyncio.create_task(never_set(), name="the-waiting-task")
    watchdog.disarm()                           # this test's own, armed by the suite
    watchdog.arm("tests/x.py::test_y", seconds=0.2, teardown=30)
    try:
        with pytest.raises(TimeoutError) as e:
            asyncio.run(main())
    finally:
        watchdog.disarm()
    assert "tests/x.py::test_y did not end in 0.2 s" in str(e.value)
    assert "the-waiting-task" in str(e.value) and "never_set" in str(e.value)


def test_a_forecast_in_a_test_never_starts_the_refresh_of_this_installations_rates(monkeypatch):
    """A fresh checkout's rates are stale, so every tree test there started the real refresh; on Python 3.12 a task
    cancelled while starting it waits for the process, and the test did not end."""
    from agents import forecast_refresh
    started = []

    async def spawn(*a, **k):
        started.append(a)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    monkeypatch.setattr(forecast_refresh.R, "stale", lambda path: True)
    assert asyncio.run(forecast_refresh.start_if_stale(lambda *a: None)) is False and not started
