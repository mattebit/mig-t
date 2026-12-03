"""Playwright implementation of the browser-driver protocol (plan §Phase 7).

Requires the ``browser`` extra (``pip install -e "python[browser]"``); Playwright
is not available in the offline build environment, so everything imports it
lazily and the mapping helpers below stay testable with fakes.

Java ``ExecuteTrack.init_driver`` parity: one browser per session, launched
with an HTTP(S) proxy pointed at ``localhost:<session port>`` (the
port-per-session routing of plan §5.4), certificate errors ignored (Java's
``ignore-certificate-errors``), 1280x1400 window. Chromium by default,
Firefox as the Java "not chrome" branch.
"""

from __future__ import annotations

from typing import Any

FIND_TIMEOUT_MS = 10_000  # Java WebDriverWait TIMEOUT = 10s


def locator_selector(elem_type: str, identifier: str) -> str:
    """Java's Selenium ``By`` factory translated to Playwright selectors.

    - ``id``    → attribute selector (exact, no escaping assumptions)
    - ``xpath`` → explicit xpath engine
    - ``link``  → an ``<a>`` whose text equals the identifier (By.linkText)
    - ``name``  → attribute selector
    - ``class`` → CSS class (Playwright matches one token of many, like
      Selenium's By.className)
    """
    if elem_type == "id":
        return f"[id='{identifier}']"
    if elem_type == "xpath":
        return f"xpath={identifier}"
    if elem_type == "link":
        return f"a:text-is('{identifier}')"
    if elem_type == "name":
        return f"[name='{identifier}']"
    if elem_type == "class":
        return f".{identifier}"
    raise ValueError(f"invalid elem_type {elem_type!r}")


class PlaywrightElement:
    """Selenium ``WebElement`` subset over a Playwright Locator."""

    def __init__(self, locator: Any, timeout_ms: int = FIND_TIMEOUT_MS):
        self._locator = locator
        self._timeout_ms = timeout_ms

    def click(self) -> None:
        self._locator.click(timeout=self._timeout_ms)

    def type_text(self, text: str) -> None:
        # sendKeys parity: keys typed into the element (fill would clear first)
        self._locator.type(text, timeout=self._timeout_ms)

    def get_text(self) -> str:
        # Java getText() returns the rendered text
        return self._locator.inner_text(timeout=self._timeout_ms)

    def get_attribute(self, name: str) -> str | None:
        return self._locator.get_attribute(name)

    def screenshot_base64(self) -> str:
        import base64

        return base64.b64encode(self._locator.screenshot(timeout=self._timeout_ms)).decode()


class PlaywrightPage:
    """One page (window handle equivalent)."""

    def __init__(self, page: Any):
        self._page = page
        self._pending_dialogs: list[Any] = []
        # Java polls for the alert up to 10x1s; capture dialogs as they appear
        page.on("dialog", lambda dialog: self._pending_dialogs.append(dialog))

    def find(
        self, elem_type: str, identifier: str, condition: str, timeout: float
    ) -> PlaywrightElement | None:
        selector = locator_selector(elem_type, identifier.strip())
        locator = self._page.locator(selector).first
        timeout_ms = int(timeout * 1000)
        try:
            if condition == "visible":
                locator.wait_for(state="visible", timeout=timeout_ms)
            elif condition == "present":
                locator.wait_for(state="attached", timeout=timeout_ms)
            else:  # clickable — Playwright has no wait_for(clickable); a
                # trial click is the equivalent probe
                locator.click(timeout=timeout_ms, trial=True)
        except Exception:  # noqa: BLE001 - Java TimeoutException path
            return None
        return PlaywrightElement(locator)

    def current_url(self) -> str:
        return self._page.url

    def pop_alert(self, accept: bool, timeout: float) -> bool:
        """Java's 10×1s alert retry loop."""
        import time

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._pending_dialogs:
                dialog = self._pending_dialogs.pop(0)
                dialog.accept() if accept else dialog.dismiss()
                return True
            time.sleep(1.0)
        return False


class PlaywrightDriver:
    """Selenium ``WebDriver`` subset over a Playwright browser context."""

    def __init__(
        self, port: int | str, headless: bool = True, browser: str = "chromium"
    ):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:  # pragma: no cover - needs the browser extra
            raise ImportError(
                "the browser adapter requires the 'browser' extra: "
                'pip install -e "python[browser]"'
            ) from exc

        self._pw = sync_playwright().start()
        engine = (
            self._pw.chromium if browser == "chromium" else self._pw.firefox
        )
        proxy = {"server": f"http://localhost:{port}"}
        self._browser = engine.launch(headless=headless)
        self._context = self._browser.new_context(
            proxy=proxy,
            ignore_https_errors=True,  # Java: ignore-certificate-errors
            viewport={"width": 1280, "height": 1400},  # Java window-size args
        )
        self._current: PlaywrightPage | None = None

    # --- BrowserDriver protocol ---------------------------------------------

    def navigate(self, url: str) -> None:
        self._page().goto(url)

    def pages(self) -> list[PlaywrightPage]:
        return [PlaywrightPage(p) for p in self._context.pages]

    def focus(self, page: PlaywrightPage) -> None:
        self._current = page

    def clear_cookies(self) -> None:
        self._context.clear_cookies()

    def handle_alert(self, accept: bool, timeout: float) -> bool:
        page = self._current or (self.pages() or [None])[0]
        if page is None:
            return False
        return page.pop_alert(accept, timeout)

    def close(self) -> None:
        try:
            self._context.close()
            self._browser.close()
        finally:
            self._pw.stop()

    # --- internals -------------------------------------------------------------

    def _page(self) -> PlaywrightPage:
        if self._current is not None:
            return self._current
        pages = self.pages()
        if not pages:
            pages = [PlaywrightPage(self._context.new_page())]
        self._current = pages[0]
        return self._current


def make_driver_factory(
    headless: bool = True, browser: str = "chromium"
) -> Any:
    """Driver factory for ``execute_active_test``: one browser per session.

    Each track-executor thread builds its own Playwright instance (the sync
    API is thread-local).
    """
    def factory(session_name: str, port: int | str) -> PlaywrightDriver:
        return PlaywrightDriver(port, headless=headless, browser=browser)

    return factory
