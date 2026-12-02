"""A key's weekly limit spread over the working week (R-210). Pure, stdlib only,
like the broker that imports it: every time is a UTC epoch in seconds, and nothing here reads a clock or the network.

OpenRouter resets a key's weekly limit on Monday at 00:00 UTC. The week is cut into working days and each day into two
parts:

    Monday       00:00 Monday to the day marker on Tuesday (05:00 by default)
    Tuesday to Friday   the day marker to the next day's
    a day's parts        its start to the split marker (12:00), and the split marker to the day's end
    Friday               its second part runs from the split marker to Monday 00:00: the weekend is one part

Each day gets what is left of the week at its start divided by the working days left: Monday 1/5, Tuesday 1/4,
Wednesday 1/3, Thursday 1/2, Friday (to Monday 00:00) all of it. A first part gets half its day; a
second part what its day has left. What a part did not spend is spread over the days after it.

`snapshots` maps a boundary's epoch to the key's `usage_weekly` read when it was crossed; Monday 00:00 is 0 by
definition. A boundary without a snapshot (the proxy was down when it passed) takes the usage now: it then counts what
was spent before the snapshot as if it had not been, and the caller logs that it was taken late.
"""

from __future__ import annotations

import calendar
import time

WORKDAYS = 5
DAY = 86400
WEEK = 7 * DAY
DAY_MARKER = 5          # UTC hour a working day starts (Monday excepted: 00:00)
SPLIT_MARKER = 12       # UTC hour a day's second part starts
DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")


def week_start(now: float) -> int:
    """Monday 00:00 UTC of the week holding `now`."""
    t = time.gmtime(now)
    midnight = calendar.timegm((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0))
    return midnight - t.tm_wday * DAY


def valid_markers(day_marker: object, split_marker: object) -> str | None:
    """Why two markers are refused, or None: whole UTC hours, the day's start before its split."""
    ok = lambda h: isinstance(h, int) and not isinstance(h, bool) and 0 <= h <= 23
    if not (ok(day_marker) and ok(split_marker)):
        return "the markers are whole hours in UTC, 0 to 23"
    if not day_marker < split_marker:
        return "the day marker must come before the split marker"
    return None


def parts(week: int, day_marker: int = DAY_MARKER, split_marker: int = SPLIT_MARKER) -> list[dict]:
    """The ten parts of the week starting at `week` (a Monday 00:00 UTC), in order: {day, half, start, end, day_start,
    day_end}. `half` is "first" or "second"; Friday's second is the weekend."""
    starts = [week] + [week + d * DAY + day_marker * 3600 for d in range(1, WORKDAYS)]
    ends = starts[1:] + [week + WEEK]
    out = []
    for d, (s, e) in enumerate(zip(starts, ends)):
        split = week + d * DAY + split_marker * 3600
        out.append({"day": d, "half": "first", "start": s, "end": split, "day_start": s, "day_end": e})
        out.append({"day": d, "half": "second", "start": split, "end": e, "day_start": s, "day_end": e})
    return out


def part_at(now: float, day_marker: int = DAY_MARKER, split_marker: int = SPLIT_MARKER) -> dict:
    """The part `now` falls in."""
    for p in parts(week_start(now), day_marker, split_marker):
        if p["start"] <= now < p["end"]:
            return p
    raise AssertionError("a week's parts cover it")


def name(p: dict) -> str:
    if p["day"] == WORKDAYS - 1 and p["half"] == "second":
        return "Friday afternoon to Monday"
    return f"{DAY_NAMES[p['day']]} {'morning' if p['half'] == 'first' else 'afternoon'}"


def allowance(now: float, limit: float, usage: float, snapshots: dict, *, day_marker: int = DAY_MARKER,
              split_marker: int = SPLIT_MARKER, taken: float = 0.0) -> dict:
    """What the agents may still spend now. `limit`: the key's weekly limit; `usage`: its `usage_weekly` now (with what
    the caller knows was spent since it read it); `taken`: what the mathematician took from the rest of the week for
    this part. Returns the part, the day's and the part's allowance, what each has spent, and `left`, never below 0."""
    p = part_at(now, day_marker, split_marker)
    week = week_start(now)

    def at(t: int) -> tuple[float, bool]:
        if t == week:
            return 0.0, False
        v = snapshots.get(t, snapshots.get(str(t)))
        return (float(v), False) if v is not None else (usage, True)

    day_snap, day_late = at(p["day_start"])
    part_snap, part_late = at(p["start"])
    day_left_at_start = max(0.0, limit - day_snap)
    day = day_left_at_start / (WORKDAYS - p["day"])
    if p["half"] == "first":
        part = day / 2
    else:
        part = max(0.0, day - max(0.0, part_snap - day_snap))
    spent_part = max(0.0, usage - part_snap)
    left = max(0.0, min(part + taken - spent_part, limit - usage))
    return {"part": name(p), "part_start": p["start"], "part_end": p["end"], "day_start": p["day_start"], "day_end": p["day_end"],
            "week_start": week, "week_end": week + WEEK,
            "day_usd": round(day, 6), "part_usd": round(part, 6), "taken_usd": round(taken, 6),
            "spent_day": round(max(0.0, usage - day_snap), 6), "spent_part": round(spent_part, 6),
            "left": round(left, 6), "late": day_late or part_late}
