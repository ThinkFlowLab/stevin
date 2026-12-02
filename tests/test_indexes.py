"""An index the agents read and no service reports is said, with the command that builds it (fast)."""

from corpus import names
from kernel import mathlib_index
from server import indexes


def test_a_missing_index_is_reported_with_its_command(tmp_path, monkeypatch):
    monkeypatch.setattr(names, "DB", tmp_path / "names.sqlite")
    monkeypatch.setattr(mathlib_index, "DB", tmp_path / "mathlib.sqlite")
    found = {(p["index"], p["state"]): p["fix"] for p in indexes.problems("abc")}
    assert found == {("names", "missing"): "./stevinctl corpus names build", ("mathlib", "missing"): "./stevinctl retriever build"}


def test_a_mathlib_index_of_another_revision_or_without_the_dump_is_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(names, "available", lambda db=None: True)
    monkeypatch.setattr(mathlib_index, "available", lambda db=None: True)
    monkeypatch.setattr(mathlib_index, "status", lambda db=None: {"rev": "abcdef1234", "complete": "no: no dump"})
    found = {p["state"]: p for p in indexes.problems("0123456789")}
    assert set(found) == {"stale", "incomplete"} and "abcdef1" in found["stale"]["text"] and "0123456" in found["stale"]["text"]
    monkeypatch.setattr(mathlib_index, "status", lambda db=None: {"rev": "abcdef1234", "complete": "yes"})
    assert indexes.problems("abcdef1234") == []
