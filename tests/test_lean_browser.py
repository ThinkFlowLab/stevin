"""Lean in the margin (R-292): the highlighter, the Lean box, the wide reader and the cheat sheet. In headless Chrome.
Marked `browser`."""

import pytest

from browser_check import check_names, run_check_page

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    return run_check_page(tmp_path_factory.mktemp("web"), "lean-view-check.html")


@pytest.mark.parametrize("name", check_names("lean-view-check.html"))
def test_lean(results, name):
    assert name in results, f"{name} did not run"
    assert results[name] is None, results[name]
