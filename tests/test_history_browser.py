"""The page's history and the review's pairing, in headless Chrome. Marked
`browser`."""

import pytest

from browser_check import check_names, run_check_page

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    return run_check_page(tmp_path_factory.mktemp("web"), "history-check.html")


@pytest.mark.parametrize("name", check_names("history-check.html"))
def test_history(results, name):
    assert name in results, f"{name} did not run"
    assert results[name] is None, results[name]
