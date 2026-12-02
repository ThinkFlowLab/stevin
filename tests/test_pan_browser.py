"""Panning a page zoomed out: a pan copies the drawn ink and fills only the strips it
uncovers, once per frame, and shows what a full redraw shows. In headless Chrome. Marked `browser`."""

import pytest

from browser_check import check_names, run_check_page

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    return run_check_page(tmp_path_factory.mktemp("web"), "pan-check.html")


@pytest.mark.parametrize("name", check_names("pan-check.html"))
def test_pan(results, name):
    assert name in results, f"{name} did not run"
    assert results[name] is None, results[name]

