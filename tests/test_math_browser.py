"""client/math.js, the page's typesetting (a paper's outline too), checked in headless Chrome. Marked `browser`."""

import pytest

from browser_check import check_names, run_check_page

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    return run_check_page(tmp_path_factory.mktemp("web"), "math-check.html")


@pytest.mark.parametrize("name", check_names("math-check.html"))
def test_math(results, name):
    assert name in results, f"{name} did not run"
    assert results[name] is None, results[name]
