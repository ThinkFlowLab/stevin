"""client/status.js without a server: a paused search service is one notice in the strip, not the
warning sign of every job. In headless Chrome. Marked `browser`."""

import pytest

from browser_check import check_names, run_check_page

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    return run_check_page(tmp_path_factory.mktemp("web"), "status-check.html")


@pytest.mark.parametrize("name", check_names("status-check.html"))
def test_status(results, name):
    assert name in results, f"{name} did not run"
    assert results[name] is None, results[name]
