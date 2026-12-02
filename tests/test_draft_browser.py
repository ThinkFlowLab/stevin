"""The Genius's unchecked draft on the client (R-233). In headless Chrome. Marked `browser`."""

import pytest

from browser_check import check_names, run_check_page

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    return run_check_page(tmp_path_factory.mktemp("web"), "draft-check.html")


@pytest.mark.parametrize("name", check_names("draft-check.html"))
def test_draft(results, name):
    assert name in results, f"{name} did not run"
    assert results[name] is None, results[name]
