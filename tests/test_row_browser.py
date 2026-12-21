"""A margin row folded and unfolded (client/margin.js, client/reply.js, client/fold.js; R-278): one line folded, its
parts in a fixed order unfolded, folds for what only shows, the answers as tabs, a note after its row. In headless
Chrome. Marked `browser`."""

import pytest

from browser_check import check_names, run_check_page

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    return run_check_page(tmp_path_factory.mktemp("web"), "row-check.html")


@pytest.mark.parametrize("name", check_names("row-check.html"))
def test_row(results, name):
    assert name in results, f"{name} did not run"
    assert results[name] is None, results[name]
