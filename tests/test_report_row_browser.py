"""A research task's report as a row of its own (client/margin.js; R-288): folded, unfolded, at work, and the
pointers both ways between it and the row it was asked on. In headless Chrome. Marked `browser`."""

import pytest

from browser_check import check_names, run_check_page

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    return run_check_page(tmp_path_factory.mktemp("web"), "report-row-check.html")


@pytest.mark.parametrize("name", check_names("report-row-check.html"))
def test_report_row(results, name):
    assert name in results, f"{name} did not run"
    assert results[name] is None, results[name]
