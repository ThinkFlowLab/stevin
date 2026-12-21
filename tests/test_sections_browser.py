"""The margin's sections (client/margin.js: sectionEl, orderAfterDrag; R-279 to R-281): text between rows set in whole,
the unplaced rows after with the only handles, removal with its undo, a drag that keeps the placed rows. In headless
Chrome. Marked `browser`."""

import pytest

from browser_check import check_names, run_check_page

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    return run_check_page(tmp_path_factory.mktemp("web"), "sections-check.html")


@pytest.mark.parametrize("name", check_names("sections-check.html"))
def test_sections_browser_check(results, name):
    assert name in results, f"{name} did not run"
    assert results[name] is None, results[name]
