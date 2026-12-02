"""The weekly key budget's schedule (proxy/budget.py): the parts of a week from the markers, and what each
part may spend (each day 1/(working days left) of what the week has left), with $100 spent to the cent and not at all."""

import calendar

from proxy import budget

MON = calendar.timegm((2026, 11, 2, 0, 0, 0))          # a Monday, 00:00 UTC
H = 3600


def at(day, hour, minute=0):
    return MON + day * 86400 + hour * H + minute * 60


def test_the_week_starts_on_monday_at_midnight_utc():
    assert budget.week_start(MON) == MON
    assert budget.week_start(at(6, 23, 59)) == MON
    assert budget.week_start(at(7, 0)) == MON + 7 * 86400


def test_the_parts_of_a_week():
    cases = [((0, 0), "Monday morning"), ((0, 11, 59), "Monday morning"), ((0, 12), "Monday afternoon"),
             ((1, 4, 59), "Monday afternoon"), ((1, 5), "Tuesday morning"), ((1, 12), "Tuesday afternoon"),
             ((4, 4, 59), "Thursday afternoon"), ((4, 5), "Friday morning"), ((4, 11, 59), "Friday morning"),
             ((4, 12), "Friday afternoon to Monday"), ((6, 23, 59), "Friday afternoon to Monday")]
    for when, name in cases:
        assert budget.name(budget.part_at(at(*when))) == name, when
    assert budget.name(budget.part_at(at(7, 0))) == "Monday morning"
    p = budget.part_at(at(0, 13))
    assert (p["start"], p["end"], p["day_end"]) == (at(0, 12), at(1, 5), at(1, 5))


def test_the_markers_move_the_parts():
    p = budget.part_at(at(1, 6), day_marker=7, split_marker=14)
    assert budget.name(p) == "Monday afternoon" and p["end"] == at(1, 7)
    assert budget.name(budget.part_at(at(2, 13), day_marker=7, split_marker=14)) == "Wednesday morning"
    assert budget.valid_markers(5, 12) is None
    assert budget.valid_markers(12, 5) and budget.valid_markers(5, 24) and budget.valid_markers(5.5, 12) and budget.valid_markers(True, 12)


def run_week(spend_all):
    """Walk the ten parts of a $100 week, spending each part's allowance (or nothing); returns {part name: allowance}."""
    usage, snaps, seen = 0.0, {}, {}
    for p in budget.parts(MON):
        snaps[p["start"]] = usage
        a = budget.allowance(p["start"] + 60, 100.0, usage, snaps)
        seen[a["part"]] = round(a["part_usd"], 2)
        if spend_all:
            usage += a["left"]
            assert budget.allowance(p["start"] + 120, 100.0, usage, snaps)["left"] == 0
    return seen, usage


def test_a_hundred_dollars_spent_to_the_cent():
    seen, usage = run_week(True)
    assert set(seen.values()) == {10.0}                         # $20 a day, $10 a part
    assert round(usage, 6) == 100.0


def test_what_a_part_leaves_carries_forward():
    seen, usage = run_week(False)
    assert seen["Monday afternoon"] == 20.0                     # the morning's $10 unspent
    assert seen["Tuesday morning"] == 12.5                      # 1/4 of $100, halved
    assert seen["Thursday morning"] == 25.0                     # 1/2 of $100, halved
    assert seen["Friday afternoon to Monday"] == 100.0 and usage == 0


def test_what_is_left_is_never_more_than_the_key_has():
    snaps = {at(4, 5): 90.0}
    a = budget.allowance(at(4, 6), 100.0, 99.0, snaps)          # Friday morning: half of the $10 left = $5, $9 spent: none
    assert a["part_usd"] == 5.0 and a["left"] == 0
    a = budget.allowance(at(4, 6), 100.0, 91.0, snaps, taken=20.0)
    assert a["left"] == 9.0                                     # taking from the week cannot pass the key's limit


def test_taking_from_the_rest_of_the_week_raises_this_part_only():
    a = budget.allowance(at(0, 1), 100.0, 10.0, {}, taken=3.0)
    assert a["left"] == 3.0
    snaps = {at(0, 12): 13.0}
    b = budget.allowance(at(0, 13), 100.0, 13.0, snaps)          # the afternoon: what the day has left, $7
    assert b["part_usd"] == 7.0 and b["left"] == 7.0


def test_a_missing_snapshot_is_taken_now_and_said_late():
    a = budget.allowance(at(2, 8), 100.0, 40.0, {})
    assert a["late"] and a["day_usd"] == 20.0 and a["spent_part"] == 0     # Wednesday: 1/3 of the $60 left
    assert not budget.allowance(at(0, 8), 100.0, 4.0, {})["late"]   # Monday 00:00 is 0 by definition
