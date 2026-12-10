"""Ids made within one millisecond stay distinct (agents/bus.py `new_id`, server/external.py `_id`)."""
import time

import pytest

from agents import bus
from server import external


@pytest.mark.parametrize("make", [bus.new_id, external._id], ids=["agents.bus.new_id", "server.external._id"])
def test_a_thousand_ids_made_within_one_millisecond_are_all_different(monkeypatch, make):
    # with 16 random bits, 1 000 ids in one millisecond share one almost surely (1 - e^-7.6); with 48, about once in 5e8
    monkeypatch.setattr(time, "time", lambda: 1796902159.292)
    ids = [make("nd") for _ in range(1000)]
    assert len({i.split("-")[1] for i in ids}) == 1, "all in one millisecond"
    assert len(set(ids)) == len(ids)
