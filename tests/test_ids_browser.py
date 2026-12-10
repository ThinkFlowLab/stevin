"""The page's ids (client/ids.js): distinct within one millisecond, and taken from crypto.getRandomValues, never
Math.random. In headless Chrome. Marked `browser`."""

import pytest

from browser_check import check_names, run_check_page

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    return run_check_page(tmp_path_factory.mktemp("web"), "ids-check.html")


@pytest.mark.parametrize("name", check_names("ids-check.html"))
def test_ids(results, name):
    assert name in results, f"{name} did not run"
    assert results[name] is None, results[name]
