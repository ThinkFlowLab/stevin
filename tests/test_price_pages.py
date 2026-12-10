"""The model services' price pages as they are today (server/catalogue.py `PRICE_PAGES`): setup reads the chosen
models' prices from them, and a service that changes its page silently leaves setup asking for every price. Reads the
public pages only, no key and no proxy. Marked `net`; run every night by .github/workflows/price-pages.yml."""

import pytest

from server import catalogue

pytestmark = pytest.mark.net


@pytest.mark.parametrize("service", sorted(catalogue.PRICE_PAGES))
def test_the_price_page_still_has_its_section_and_a_price_per_million_tokens(service):
    url, heading = catalogue.PRICE_PAGES[service]
    page = catalogue.fetch_page(url)
    assert any(ln.startswith("#") and ln.lstrip("#").strip().lower() == heading.lower() for ln in page.splitlines()), \
        f"{url} has no section '{heading}' any more"
    prices = catalogue.page_prices(page, heading)
    # one model is enough: a service may offer only one or two
    assert prices, f"{url}: no table under '{heading}' has the input and output columns setup looks for"
    for name, (cin, cout) in prices.items():
        # dollars per million tokens: a price in another unit (per thousand, per token) falls outside
        assert 0 <= cin < 1000 and 0 <= cout < 1000, f"{url}: {name} at ${cin} / ${cout} per million tokens"
