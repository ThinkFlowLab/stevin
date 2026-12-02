"""The margin's live count of a job's model call: in place on its row,
with Stop as the lane's second tap. In headless Chrome. Marked `browser`."""

import pytest

from browser_check import check_names, run_check_page

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    return run_check_page(tmp_path_factory.mktemp("web"), "live-check.html")


@pytest.mark.parametrize("name", check_names("live-check.html"))
def test_live(results, name):
    assert name in results, f"{name} did not run"
    assert results[name] is None, results[name]
