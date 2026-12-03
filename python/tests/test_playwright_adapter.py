"""Tests for the Playwright adapter mapping helpers (offline, no Playwright)."""

import pytest

from migt.browser.playwright_adapter import locator_selector


def test_locator_id():
    assert locator_selector("id", "btn") == "[id='btn']"


def test_locator_xpath():
    assert locator_selector("xpath", "/html/body/div") == "xpath=/html/body/div"


def test_locator_link():
    assert locator_selector("link", "Login") == "a:text-is('Login')"


def test_locator_name_and_class():
    assert locator_selector("name", "user") == "[name='user']"
    assert locator_selector("class", "btn") == ".btn"


def test_locator_unknown_type():
    with pytest.raises(ValueError):
        locator_selector("ghost", "x")


def test_factory_needs_extra():
    """Playwright is not installed offline: the adapter must fail loudly."""
    try:
        import playwright  # noqa: F401

        pytest.skip("playwright installed")
    except ImportError:
        from migt.browser.playwright_adapter import make_driver_factory

        with pytest.raises(ImportError, match="browser.*extra|extra.*browser"):
            make_driver_factory()("s1", 8081)
