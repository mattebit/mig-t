"""Browser-driver protocol for session tracks (plan §Phase 7).

The engine core stays importable without Playwright: a *driver* is any object
providing the small surface below (duck-typed, like the mitmproxy transport).
``migt.browser.playwright_adapter`` supplies the real implementation; tests
supply fakes.

The surface mirrors the subset of Selenium ``WebDriver`` that Java
``ExecuteTrack`` uses, so the port can stay line-faithful:

- ``navigate`` ← ``driver.get(url)``
- ``pages`` / ``focus`` ← window handles + ``switchTo().window``
- ``Page.find`` ← ``findElement(By...)`` with the three Java wait modes
  (``clickable`` / ``visible`` / ``present``); returns ``None`` on the Java
  ``TimeoutException`` path
- ``Element.click`` / ``type_text`` ← ``click()`` / ``sendKeys()``
- ``Element.get_text`` ← ``getText()``, ``get_attribute`` ← ``getAttribute``
- ``Element.screenshot_base64`` ← ``getScreenshotAs(BASE64)``
- ``clear_cookies`` ← ``manage().deleteAllCookies()``
- ``handle_alert`` ← the 10×1s ``switchTo().alert()`` retry loop
- ``current_url`` ← ``getCurrentUrl()``
- ``close`` ← ``driver.close()``
"""

from __future__ import annotations

from typing import Protocol


class Element(Protocol):
    """One located page element (Selenium ``WebElement`` subset)."""

    def click(self) -> None: ...

    def type_text(self, text: str) -> None: ...

    def get_text(self) -> str: ...

    def get_attribute(self, name: str) -> str | None: ...

    def screenshot_base64(self) -> str: ...


class Page(Protocol):
    """One browser window/tab (Selenium window-handle subset)."""

    def find(
        self, elem_type: str, identifier: str, condition: str, timeout: float
    ) -> Element | None:
        """Locate an element; ``condition`` is ``clickable``/``visible``/
        ``present`` (Java's three WebDriverWait variants). None on timeout."""
        ...

    def current_url(self) -> str: ...


class BrowserDriver(Protocol):
    """The whole browser for one session (Selenium ``WebDriver`` subset)."""

    def navigate(self, url: str) -> None: ...

    def pages(self) -> list[Page]: ...

    def focus(self, page: Page) -> None: ...

    def clear_cookies(self) -> None: ...

    def handle_alert(self, accept: bool, timeout: float) -> bool:
        """Wait for an alert (Java retries 10×1s) and accept/dismiss it.
        False when no alert appeared."""

    def close(self) -> None: ...
