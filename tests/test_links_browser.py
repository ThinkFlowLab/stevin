"""A link out of the page (client/links.js): only http and https. In headless Chrome. Marked `browser`."""

import pytest

from browser_check import check_names, run_check_page

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    return run_check_page(tmp_path_factory.mktemp("web"), "links-check.html")


@pytest.mark.parametrize("name", check_names("links-check.html"))
def test_links(results, name):
    assert name in results, f"{name} did not run"
    assert results[name] is None, results[name]
