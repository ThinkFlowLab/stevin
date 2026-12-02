"""The link's suspend and wake (hidden tabs let go of their socket). In headless Chrome. Marked `browser`."""

import pytest

from browser_check import check_names, run_check_page

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    return run_check_page(tmp_path_factory.mktemp("web"), "ws-check.html")


@pytest.mark.parametrize("name", check_names("ws-check.html"))
def test_ws(results, name):
    assert name in results, f"{name} did not run"
    assert results[name] is None, results[name]
