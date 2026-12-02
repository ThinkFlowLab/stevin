"""The row's verb buttons while a lane is at work: only the verb
running is its stop; the lane's other verbs are greyed, saying when they become available. In headless Chrome. Marked
`browser`."""

import pytest

from browser_check import check_names, run_check_page

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    return run_check_page(tmp_path_factory.mktemp("web"), "verbs-check.html")


@pytest.mark.parametrize("name", check_names("verbs-check.html"))
def test_verbs(results, name):
    assert name in results, f"{name} did not run"
    assert results[name] is None, results[name]
