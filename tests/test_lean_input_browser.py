"""client/leaninput.js, Lean's input method for the text tool, checked in headless Chrome with the vendored
table (client/vendor/lean-abbreviations.json): the core typed character by character, and a real textarea. Marked
`browser`; the table itself is checked in the fast suite (tests/test_lean_table.py)."""

import pytest

from browser_check import check_names, run_check_page

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    return run_check_page(tmp_path_factory.mktemp("web"), "lean-check.html")


@pytest.mark.parametrize("name", check_names("lean-check.html"))
def test_lean_input(results, name):
    assert name in results, f"{name} did not run"
    assert results[name] is None, results[name]
