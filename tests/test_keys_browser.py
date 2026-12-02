"""client/keys.js, the page's keys, checked in headless Chrome with real KeyboardEvents on real elements:
typing into a text box, a field or a composition never reaches the page's shortcuts. Marked `browser`."""

import pytest

from browser_check import check_names, run_check_page

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    return run_check_page(tmp_path_factory.mktemp("web"), "keys-check.html")


@pytest.mark.parametrize("name", check_names("keys-check.html"))
def test_keys(results, name):
    assert name in results, f"{name} did not run"
    assert results[name] is None, results[name]
