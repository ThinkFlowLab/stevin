"""client/preamble.js, the preamble indicator's three states: ✓ for none,
ⓘ for listed declarations shown whole, ✗ for an axiom. In headless Chrome. Marked `browser`."""

import pytest

from browser_check import check_names, run_check_page

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    return run_check_page(tmp_path_factory.mktemp("web"), "preamble-check.html")


@pytest.mark.parametrize("name", check_names("preamble-check.html"))
def test_preamble(results, name):
    assert name in results, f"{name} did not run"
    assert results[name] is None, results[name]
