"""A page's history as the Chair reads it (server/timeline.py), on a recorded page folded to seq 3600: a moment when the
mathematician was stuck (tests/fixtures/pages/sum-free-18.jsonl.gz, the page made small)."""

import gzip
import json
import re
from pathlib import Path
from server.store import parse_log

import pytest

from server.timeline import lines_of, timeline

PAGE = Path(__file__).parent / "fixtures" / "pages" / "sum-free-18.jsonl.gz"


@pytest.fixture(scope="module")
def page18():
    evs = parse_log(gzip.open(PAGE, "rt", encoding="utf-8").read())     # its events, without its format line
    return [e for e in evs if e["seq"] <= 3600]


def test_it_says_what_matters_and_leaves_ink_out(page18):
    t = timeline(page18)
    lines = t.splitlines()
    assert 180 < len(lines) < 300 and len(t) < 40_000
    assert not any(" stroke" in l.split(" ", 3)[3][:8] for l in lines)
    assert any(l.endswith("[about c16]") and " n6 written, note" in l for l in lines)      # the notes in force, by identifier
    assert any("given notes n6" in l for l in lines)                                     # and the jobs they steered
    assert any(" d28 written, definition" in l for l in lines)                           # the definition at fault
    assert any("c17 ideas by genius, ill-posed" in l and "d28" in l for l in lines)


def test_forgotten_rows_stay_marked_forgotten(page18):
    t = timeline(page18)
    assert "n3 written, note" in t and "[forgotten at s3272]" in t and "forgot n3" in t


def test_every_line_has_its_seq_and_time(page18):
    for seq, _about, line in lines_of(page18):
        assert re.match(rf"s{seq} \d\d-\d\d \d\d:\d\d ", line), line


def test_over_the_cap_the_oldest_part_is_folded_per_row(page18):
    t = timeline(page18, cap_chars=8000)
    head, *rest = t.splitlines()
    assert head.startswith("earlier, s") and "folded per row" in head
    assert any(re.match(r"  [cdqenfo]\d+: ", l) for l in rest)              # the early rows, a line each
    assert len(t) < 8000 + 4000                                    # the newest lines in full, the rest a line per row
    assert t.splitlines()[-1].startswith("s3600 ")
