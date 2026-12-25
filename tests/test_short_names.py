"""A row's short name is Stevin's bookkeeping: whatever name the model proposes, the row is written under one that the
server accepts and that no other row of the page has."""
import asyncio
import json

import pytest

from agents import conjecturer
from agents.schemas import parse_claims
from server.store import validate


def rows(*claims: dict) -> list[dict]:
    return parse_claims(json.dumps({"reading": "r", "claims": [{"prose": "p", "kind": "claim", **c} for c in claims]}))["claims"]


def refused(short: str) -> str | None:
    return validate({"type": "claim", "id": "c-1", "strokeIds": ["s-1"], "prose": "p", "short": short})


@pytest.mark.parametrize("proposed, short", [
    ("palindrome-12-div-11", "palindrome-12-div-11"),                       # a valid name stays as it is
    ("Sum_Free", "sum-free"),
    ("12-digit-palindrome-div-11", "row-12-digit-palindrome-div-11"),       # the number says which claim it is: kept
    ("12-digit-palindromic-number-divisible-by-eleven", "row-12-digit-palindromic-numbe"),
    ("2n+1", "row-2n-1"),
    ("-3-points", "row-3-points"),
    ("7", "row-7"),
    ("§", "claim"),
])
def test_a_proposed_name_becomes_one_the_server_accepts(proposed, short):
    (row,) = rows({"short": proposed})
    assert row["short"] == short
    assert refused(row["short"]) is None


def test_a_row_that_depends_on_a_repaired_name_still_names_that_row():
    first, second = rows({"short": "3-points"}, {"short": "circle", "depends_on": ["3-points", "c4"]})
    assert second["dependsOn"] == [first["short"], "c4"]


class Asked(set):
    """The names taken, which fails a search that does not end instead of letting it hang the suite."""
    asked = 0

    def __contains__(self, name):
        self.asked += 1
        assert self.asked < 1000, "the search for a free name does not end"
        return super().__contains__(name)


@pytest.mark.parametrize("length", [1, 27, 28, 29, 30, 31])
def test_a_taken_name_gets_a_number_at_every_length(length):
    name = "a" * length
    taken = Asked({name})
    for _ in range(120):                                # past -99, where the number takes one more character
        taken.asked = 0
        short = conjecturer.free_name(name, taken)
        assert not set.__contains__(taken, short) and refused(short) is None
        taken.add(short)


def test_the_same_claim_read_again_is_written_under_another_name():
    """The path of a lasso: the reply's name starts with a number and fills the whole length, and the page has it."""
    class Bus:
        def __init__(self): self.log = []
        async def append(self, ev): self.log.append(ev); return ev
    bus, page = Bus(), []
    for _ in range(2):
        parsed = {"reading": "r", "claims": rows({"short": "12-digit-palindromic-number-divisible-by-eleven"})}
        asyncio.run(conjecturer._write_rows(bus, {"id": "r-1", "strokeIds": ["s-1"]}, parsed, page, {"seconds": 1.0}, lambda *a: None))
        page = [{"short": e["short"]} for e in bus.log]
    assert [e["short"] for e in bus.log] == ["row-12-digit-palindromic-numbe", "row-12-digit-palindromic-num-2"]
    assert [validate(e) for e in bus.log] == [None, None]
