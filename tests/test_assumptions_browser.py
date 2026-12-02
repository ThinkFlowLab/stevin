"""An assumption row's detail, a claim's "Under a1" with its set-aside taps, and the drift (R-170 to R-173). In headless
Chrome. Marked `browser`."""

import pytest

from browser_check import check_names, run_check_page

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    return run_check_page(tmp_path_factory.mktemp("web"), "assumptions-check.html")


@pytest.mark.parametrize("name", check_names("assumptions-check.html"))
def test_assumptions(results, name):
    assert name in results, f"{name} did not run"
    assert results[name] is None, results[name]
