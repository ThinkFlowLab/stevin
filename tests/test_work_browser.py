"""The Formaliser's work on a row, task by task, on the client (R-291). In headless Chrome. Marked `browser`."""

import pytest

from browser_check import check_names, run_check_page

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    return run_check_page(tmp_path_factory.mktemp("web"), "work-check.html")


@pytest.mark.parametrize("name", check_names("work-check.html"))
def test_work(results, name):
    assert name in results, f"{name} did not run"
    assert results[name] is None, results[name]
