"""A page's log names its format, and a release migrates older logs offline (server/migrate.py, R-240 to R-244)."""
import gzip
import hashlib
import json
from pathlib import Path

import pytest

from server import migrate
from server.store import FormatError, PageStore, fold

FIXTURES = Path(__file__).resolve().parent / "fixtures"
EXPECTED = json.loads((FIXTURES / "formats" / "expected.json").read_text())
B = {"board": "t", "page": "1", "author": "x", "t0": 1}


def events_of(name: str) -> list[dict]:
    path = Path(__file__).resolve().parent.parent / name
    if path.suffix == ".gz":
        return [json.loads(line) for line in gzip.open(path, "rt", encoding="utf-8") if line.strip()]
    return migrate.read_log(path)[1]


def write_v0(root: Path, events: list[dict], board="t", page="1", extra: bytes = b"") -> Path:
    p = root / board / f"{page}.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"".join(json.dumps(e).encode() + b"\n" for e in events) + extra)
    return p


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_every_format_0_fixture_migrates_to_the_state_it_had(name):
    """The fixtures are pages recorded in format 0; their state after the migration is stored, so that the fold's reading of
    the old shapes can go and the state is shown to stay."""
    old = events_of(name)
    new = migrate.upgrade(old, EXPECTED[name]["from"], EXPECTED[name]["to"])
    assert migrate.check(old, new, EXPECTED[name]["from"], EXPECTED[name]["to"]) is None
    assert hashlib.sha256(migrate.states(new).encode()).hexdigest() == EXPECTED[name]["state"]


def test_a_cancel_without_a_job_lists_what_it_takes_back():
    old = events_of("tests/fixtures/formats/v0/sum-free-18.jsonl.gz")
    new = migrate.upgrade(old, 0)
    cancels = [e for e in new if e["type"] == "cancel"]
    assert cancels and all(isinstance(c.get("withdraws"), list) or c.get("job") for c in cancels)
    assert fold(old)["claims"] == fold(new)["claims"]


def test_the_older_shapes_are_written_out():
    old = [{**B, "type": "lasso", "id": "l1", "seq": 1, "strokeIds": ["s1"], "polygon": [[0, 0], [1, 0], [1, 1]]},
           {**B, "type": "recognition", "id": "r1", "seq": 2, "strokeIds": ["s1"], "kind": "expression", "text": "x"},
           {**B, "type": "reply", "id": "rp", "claimId": "c1", "mode": "answer", "outcome": "answered", "restated": "r", "short": "s",
            "steps": [{"label": "recalled", "text": "a theorem"}], "further": [], "objections": [], "rounds": 1},
           {**B, "type": "timing", "id": "tm", "kind": "lasso", "lassoId": "l1", "lassoToCardMs": 900}]
    new = migrate.upgrade(old, 0)
    assert new[1]["lassoId"] == "l1"
    assert new[2]["steps"][0] == {"label": "remembered", "text": "a theorem", "kind": "claim"}
    assert new[3]["lassoToRecognitionMs"] == 900 and "lassoToCardMs" not in new[3]
    assert "lassoId" not in old[1]                      # the step works on a copy


def test_migrate_rewrites_keeps_the_original_and_restore_puts_it_back(tmp_path):
    original = write_v0(tmp_path, events_of("tests/fixtures/formats/v0/calculus-10.jsonl.gz"), extra=b"\x00" * 40 + b"\n")
    before = original.read_bytes()
    said = []
    assert migrate.migrate(tmp_path, say=said.append) == 0
    assert migrate.version_of(original) == migrate.CURRENT and "1 unreadable line(s) left out" in said[0]
    st = PageStore(tmp_path, "t", "1")
    assert st.format == migrate.CURRENT and st.events[0]["type"] == "setting"      # the format line is no event
    assert migrate.migrate(tmp_path, say=said.append) == 0 and said[-1] == f"records: every page is in format {migrate.CURRENT}"
    assert migrate.restore(tmp_path, say=said.append) == 0
    assert original.read_bytes() == before


def test_a_page_whose_state_would_change_is_refused_and_left_as_it_was(tmp_path, monkeypatch):
    p = write_v0(tmp_path, [{**B, "type": "stroke", "id": "s1", "seq": 1, "points": [[0, 0, .5, 0, 0, 0]]}])
    before = p.read_bytes()
    monkeypatch.setitem(migrate.STEPS, 0, lambda evs: [])           # a step that loses the page's ink
    said = []
    assert migrate.migrate(tmp_path, say=said.append) == 1
    assert "refused, left as it was: the migration would add, drop or reorder events" in said[0] and p.read_bytes() == before


def test_a_step_that_changes_what_it_does_not_declare_is_refused(tmp_path, monkeypatch):
    ev = {**B, "type": "stroke", "id": "s1", "seq": 1, "points": [[0, 0, .5, 0, 0, 0]]}
    p = write_v0(tmp_path, [ev])
    monkeypatch.setitem(migrate.STEPS, 0, lambda evs: [{**e, "colour": "red"} for e in evs])
    said = []
    assert migrate.migrate(tmp_path, say=said.append) == 1
    assert "event s1 (stroke): colour changed" in said[0] and migrate.version_of(p) == 0


def test_a_format_the_fold_still_reads_is_also_folded_before_and_after(monkeypatch):
    old = [{**B, "type": "stroke", "id": "s1", "seq": 1, "points": [[0, 0, .5, 0, 0, 0]]},
           {**B, "type": "erase", "id": "e1", "seq": 2, "strokeIds": ["s1"]}]
    new = [old[0], {**old[1], "strokeIds": ["s9"]}]                  # the erase now takes nothing
    monkeypatch.setitem(migrate.CHANGES, 0, {"erase": {"strokeIds"}})
    assert migrate.check(old, new, 0) is None                        # declared, and format 0 is no longer folded
    monkeypatch.setattr(migrate, "FOLD_READS", {0})
    assert migrate.check(old, new, 0) == "the page would fold to another state"


def test_a_format_outside_the_window_is_refused_with_the_release_that_migrates_it(monkeypatch):
    with pytest.raises(migrate.FormatError, match="newer than this release"):
        migrate.upgrade([], migrate.CURRENT + 1)
    monkeypatch.setattr(migrate, "STEPS", {})
    monkeypatch.setattr(migrate, "DROPPED", {0: "release 2026.12"})
    with pytest.raises(migrate.FormatError, match="migrate it with release 2026.12 first"):
        migrate.upgrade([], 0)


def test_a_new_log_names_its_format_and_an_older_one_takes_no_event(tmp_path):
    st = PageStore(tmp_path, "t", "1")
    st.append({**B, "type": "stroke", "id": "s1", "points": [[0, 0, .5, 0, 0, 0]]})
    assert json.loads(st.path.read_text().splitlines()[0]) == migrate.header() and st.format == migrate.CURRENT
    write_v0(tmp_path, [{**B, "type": "stroke", "id": "s1", "seq": 1, "points": [[0, 0, .5, 0, 0, 0]]}], page="2")
    old = PageStore(tmp_path, "t", "2")
    assert old.format == 0 and [e["id"] for e in old.events] == ["s1"]
    with pytest.raises(FormatError, match="records migrate"):
        old.append({**B, "type": "stroke", "id": "s2", "points": [[0, 0, .5, 0, 0, 0]]})


def test_only_pages_are_migrated(tmp_path):
    write_v0(tmp_path, [{**B, "type": "stroke", "id": "s1", "seq": 1, "points": [[0, 0, .5, 0, 0, 0]]}])
    write_v0(tmp_path / ".trash", [{**B, "type": "stroke", "id": "s9", "seq": 1, "points": [[0, 0, .5, 0, 0, 0]]}], board="old")
    (tmp_path / "lessons.jsonl").write_text('{"action": "keep"}\n')
    assert [p.relative_to(tmp_path).as_posix() for p in migrate.outdated(tmp_path)] == [".trash/old/1.jsonl", "t/1.jsonl"]
    migrate.migrate(tmp_path, say=lambda s: None)
    assert migrate.outdated(tmp_path) == [] and (tmp_path / "lessons.jsonl").read_text() == '{"action": "keep"}\n'


def test_restore_takes_back_only_the_last_run_and_only_once(tmp_path, monkeypatch):
    write_v0(tmp_path, [{**B, "type": "stroke", "id": "s1", "seq": 1, "points": [[0, 0, .5, 0, 0, 0]]}])
    migrate.migrate(tmp_path, say=lambda s: None)               # a run that rewrote the page
    write_v0(tmp_path, [{**B, "type": "stroke", "id": "s2", "seq": 1, "points": [[0, 0, .5, 0, 0, 0]]}], page="2")
    monkeypatch.setitem(migrate.STEPS, 0, lambda evs: [])
    assert migrate.migrate(tmp_path, say=lambda s: None) == 1   # a run that rewrote nothing
    assert migrate.restore(tmp_path, say=lambda s: None) == 1   # the earlier run is not taken back by it
    assert migrate.version_of(tmp_path / "t" / "1.jsonl") == migrate.CURRENT


def test_a_page_signed_outside_the_namespace_keeps_its_ink_and_rows_and_loses_its_formal_work():
    """Format 2 → 3: a page whose statements were all signed outside `namespace Page` keeps every stroke, erasure,
    lasso, reading and row, and loses its formalisations and proofs (statements, signatures, certificates, searches and
    the jobs that wrote them); its rows are `open` again, none running."""
    old = events_of("tests/fixtures/formats/v2-outside-namespace.jsonl")
    new = migrate.upgrade(old, 2)
    assert migrate.check(old, new, 2) is None
    for t in ("stroke", "erase", "lasso", "recognition", "claim", "view"):
        assert sum(e["type"] == t for e in new) == sum(e["type"] == t for e in old), t
    assert not any(e["type"] in migrate.FORMAL_TYPES for e in new)
    assert any(e["type"] == "statement" for e in old) and len(new) < len(old)
    st = fold(new)
    assert st["claims"] and all("proved" not in (c.get("marks") or []) for c in st["claims"])


def test_a_page_with_both_kinds_is_refused_and_a_page_inside_the_namespace_is_left_as_it_is():
    from agents import page_lean
    inside = {**B, "type": "statement", "id": "st2", "claimId": "c1", "theorem": "t", "kind": "claim",
              "lean": page_lean.page_file([], "theorem t : True := by\n  sorry")}
    outside = {**inside, "id": "st1", "lean": "import Mathlib\n\ntheorem t : True := by\n  sorry\n"}
    with pytest.raises(migrate.MixedPage):
        migrate.upgrade([outside, inside], 2)
    assert migrate.upgrade([inside], 2) == [inside]
