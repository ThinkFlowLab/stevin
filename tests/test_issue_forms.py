"""The issue forms: an issue's kind is the start of its title, and a form sets no label.

Labels are for prioritising (an area, `blocker`) and are given when an issue is read, so a form that named one would
either repeat the title or name a label the repository does not have.
"""
import re
from pathlib import Path

import pytest

FORMS = sorted((Path(__file__).resolve().parent.parent / ".github" / "ISSUE_TEMPLATE").glob("[0-9]-*.yml"))


def top_level(form: Path) -> dict[str, str]:
    """The form's top-level scalar keys, read from the lines that start in column one."""
    keys = {}
    for line in form.read_text().splitlines():
        m = re.match(r"([a-z_]+):\s*(.*)$", line)
        if m:
            keys[m.group(1)] = m.group(2).strip()
    return keys


def test_there_is_a_form_per_kind():
    assert [f.name for f in FORMS] == ["1-defect.yml", "2-change.yml", "3-feature.yml"]


@pytest.mark.parametrize("form", FORMS, ids=lambda f: f.name)
def test_the_title_starts_with_the_kind(form):
    keys = top_level(form)
    assert keys["title"] == f'"[{keys["name"]}] "'


@pytest.mark.parametrize("form", FORMS, ids=lambda f: f.name)
def test_a_form_sets_no_label(form):
    assert "labels" not in top_level(form)
