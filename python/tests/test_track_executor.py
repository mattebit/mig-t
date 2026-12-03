"""TrackExecutor tests (Java ExecuteTrack port) with a fake browser driver."""

import threading

import pytest

from migt.domain.variables import Var
from migt.engine.tracks import SNAPSHOT, TrackCallbacks, TrackExecutor
from migt.errors import MIGTRuntimeError
from migt.language.track import Track


class FakeElement:
    def __init__(self, text="", attributes=None, clickable=True):
        self.text = text
        self.attributes = attributes or {}
        self.clickable = clickable
        self.clicked = False
        self.typed = []

    def click(self):
        self.clicked = True

    def type_text(self, text):
        self.typed.append(text)

    def get_text(self):
        return self.text

    def get_attribute(self, name):
        return self.attributes.get(name)

    def screenshot_base64(self):
        return self.attributes.get("shot", "SHOT")


class FakePage:
    def __init__(self, elements=None, url="https://x.org/start"):
        self.elements = elements or {}
        self.url = url

    def find(self, elem_type, identifier, condition, timeout):
        element = self.elements.get(elem_type, {}).get(identifier)
        if element is None:
            return None
        if condition == "clickable" and not element.clickable:
            return None
        return element

    def current_url(self):
        return self.url


class FakeDriver:
    def __init__(self, page, alert=None):
        self.page = page
        self.alert = alert
        self.cookies_cleared = 0
        self.navigated = []
        self.closed = False
        self.focused = []

    def navigate(self, url):
        self.navigated.append(url)
        self.page.url = url

    def pages(self):
        return [self.page]

    def focus(self, page):
        self.focused.append(page)

    def clear_cookies(self):
        self.cookies_cleared += 1

    def handle_alert(self, accept, timeout):
        if self.alert is None:
            return False
        self.alert_handled = accept
        self.alert = None
        return True

    def close(self):
        self.closed = True


def _callbacks(record):
    return TrackCallbacks(
        on_next_session_action=lambda a, o, c, u: record.append(("next", u)),
        on_ask_pause=lambda: False,
        on_ask_stop=lambda: False,
        on_ask_clear_cookie=lambda: False,
        on_update_track=lambda: None,
        on_set_var=lambda v: record.append(("var", v)),
        on_execute_done=lambda errors, url: record.append(("done", errors, url)),
        on_assert_done=lambda result: record.append(("assert", result)),
        on_error=lambda: record.append(("error",)),
    )


def _run(executor):
    thread = threading.Thread(target=executor.run)
    thread.start()
    thread.join(timeout=10)
    assert not thread.is_alive()


# --- simple actions -------------------------------------------------------------------

def test_open_and_wait_and_clear_cookies():
    driver = FakeDriver(FakePage())
    track = Track("open | https://x.org/one |\nwait | 0 |\nclear cookies |")
    record = []
    executor = TrackExecutor(driver, track, "s1", _callbacks(record), action_delay=0.0)
    _run(executor)
    assert driver.navigated == ["https://x.org/one"]
    assert driver.cookies_cleared == 1
    # completion: done(errors=False, "")
    assert record[-1] == ("done", False, "")
    assert driver.closed


def test_set_var():
    driver = FakeDriver(FakePage())
    track = Track("set var | name | value")
    record = []
    executor = TrackExecutor(driver, track, "s1", _callbacks(record), action_delay=0.0)
    _run(executor)
    assert ("var", Var("name", "value")) in record


# --- element actions -------------------------------------------------------------------

def test_click_element():
    element = FakeElement()
    driver = FakeDriver(FakePage({"id": {"btn": element}}))
    track = Track("click | id=btn |")
    record = []
    executor = TrackExecutor(driver, track, "s1", _callbacks(record), action_delay=0.0)
    _run(executor)
    assert element.clicked
    assert record[-1] == ("done", False, "")


def test_type_content():
    element = FakeElement()
    driver = FakeDriver(FakePage({"id": {"user": element}}))
    record = []
    executor = TrackExecutor(
        FakeDriver(FakePage({"id": {"user": element}})), Track("type | id=user | hello"),
        "s1", _callbacks(record), action_delay=0.0,
    )
    _run(executor)
    assert element.typed == ["hello"]


def test_missing_element_click_fails_with_errors():
    driver = FakeDriver(FakePage({}))
    record = []
    executor = TrackExecutor(driver, Track("click | id=ghost |"), "s1",
                             _callbacks(record), action_delay=0.0)
    _run(executor)
    # Java TimeoutException path: done(errors=True) with last URL
    assert ("done", True, "https://x.org/start") in record
    assert driver.closed


def test_assert_visible_pass():
    element = FakeElement()
    driver = FakeDriver(FakePage({"id": {"go": element}}))
    record = []
    executor = TrackExecutor(driver, Track("assert visible | id=go |"), "s1",
                             _callbacks(record), action_delay=0.0)
    _run(executor)
    assert record[-1] == ("assert", True)


def test_assert_clickable_missing_fails():
    driver = FakeDriver(FakePage({}))
    record = []
    executor = TrackExecutor(driver, Track("assert clickable | id=ghost |"), "s1",
                             _callbacks(record), action_delay=0.0)
    _run(executor)
    assert record[-1] == ("assert", False)


def test_assert_not_clickable_when_clickable_fails():
    element = FakeElement(clickable=True)
    driver = FakeDriver(FakePage({"id": {"b": element}}))
    record = []
    executor = TrackExecutor(driver, Track("assert not clickable | id=b |"), "s1",
                             _callbacks(record), action_delay=0.0)
    _run(executor)
    assert record[-1] == ("assert", False)


def test_assert_not_clickable_when_gone_times_out():
    # Java quirk: with the element missing, the clickable wait times out ->
    # TimeoutException -> done(errors=True) — the "success" path of a
    # not-clickable assert in an incorrect-flow test
    driver = FakeDriver(FakePage({}))
    record = []
    executor = TrackExecutor(driver, Track("assert not clickable | id=b |"), "s1",
                             _callbacks(record), action_delay=0.0)
    _run(executor)
    assert ("done", True, "https://x.org/start") in record


def test_assert_element_content_is_passes_then_continues():
    element = FakeElement(text="hello")
    driver = FakeDriver(FakePage({"id": {"t": element}}))
    track = Track("assert element content is | id=t | hello\nwait | 0 |")
    record = []
    executor = TrackExecutor(driver, track, "s1", _callbacks(record), action_delay=0.0)
    _run(executor)
    # passing content assert does NOT end the track (Java break semantics)
    assert record[-1] == ("done", False, "")


def test_assert_element_content_is_fails():
    element = FakeElement(text="other")
    driver = FakeDriver(FakePage({"id": {"t": element}}))
    record = []
    executor = TrackExecutor(driver, Track("assert element content is | id=t | hello"),
                             "s1", _callbacks(record), action_delay=0.0)
    _run(executor)
    assert record[-1] == ("assert", False)


def test_assert_elem_class_has():
    element = FakeElement(attributes={"class": "btn primary"})
    driver = FakeDriver(FakePage({"class": {"btn": element}}))
    record = []
    executor = TrackExecutor(driver, Track("assert element class has | class=btn | primary"),
                             "s1", _callbacks(record), action_delay=0.0)
    _run(executor)
    assert record[-1] == ("done", False, "")


def test_assert_elem_has_attribute_missing_fails():
    element = FakeElement(attributes={})
    driver = FakeDriver(FakePage({"id": {"t": element}}))
    record = []
    executor = TrackExecutor(driver, Track("assert element has attribute | id=t | disabled"),
                             "s1", _callbacks(record), action_delay=0.0)
    _run(executor)
    assert record[-1] == ("assert", False)


def test_assert_elem_not_has_attribute_present_fails():
    element = FakeElement(attributes={"disabled": "true"})
    driver = FakeDriver(FakePage({"id": {"t": element}}))
    record = []
    executor = TrackExecutor(driver, Track("assert element not has attribute | id=t | disabled"),
                             "s1", _callbacks(record), action_delay=0.0)
    _run(executor)
    assert record[-1] == ("assert", False)


# --- snapshot / diff / equals ------------------------------------------------------------

def test_snapshot_then_diff_equal_ends_track():
    element = FakeElement(attributes={"shot": "SAME"})
    driver = FakeDriver(FakePage({"id": {"e": element}}))
    SNAPSHOT["base64"] = ""
    record = []
    executor = TrackExecutor(
        driver, Track("snapshot | id=e |\ndiff | id=e |"), "s1",
        _callbacks(record), action_delay=0.0,
    )
    _run(executor)
    assert SNAPSHOT["base64"] == "SAME"
    # Java: DIFF equal -> done(errors=True) — success for incorrect-flow tests
    assert ("done", True, "https://x.org/start") in record


def test_equals_different_ends_track():
    element = FakeElement(attributes={"shot": "OTHER"})
    driver = FakeDriver(FakePage({"id": {"e": element}}))
    SNAPSHOT["base64"] = "SAME"
    record = []
    executor = TrackExecutor(driver, Track("equals | id=e |"), "s1",
                             _callbacks(record), action_delay=0.0)
    _run(executor)
    assert ("done", True, "https://x.org/start") in record


def test_equals_same_continues():
    element = FakeElement(attributes={"shot": "SAME"})
    driver = FakeDriver(FakePage({"id": {"e": element}}))
    SNAPSHOT["base64"] = "SAME"
    track = Track("equals | id=e |\nwait | 0 |")
    record = []
    executor = TrackExecutor(driver, track, "s1", _callbacks(record), action_delay=0.0)
    _run(executor)
    assert record[-1] == ("done", False, "")


# --- alert / cookies / stop ----------------------------------------------------------------

def test_alert_accept_clears_cookies_afterwards():
    driver = FakeDriver(FakePage(), alert="pending")
    track = Track("alert | accept |")
    record = []
    executor = TrackExecutor(driver, track, "s1", _callbacks(record), action_delay=0.0)
    _run(executor)
    assert driver.alert_handled is True
    # Java fallthrough: cookies cleared after every alert action
    assert driver.cookies_cleared == 1


def test_no_alert_reports_driver_failure():
    # Deviation: Java NPE-kills the thread (hangs the executor); we report
    # done(errors=True)
    driver = FakeDriver(FakePage())
    record = []
    executor = TrackExecutor(driver, Track("alert | accept |"), "s1",
                             _callbacks(record), action_delay=0.0)
    _run(executor)
    assert ("done", True, "https://x.org/start") in record


def test_invalid_locator_errors():
    driver = FakeDriver(FakePage({}))
    record = []
    executor = TrackExecutor(driver, Track("click | ghost=btn |"), "s1",
                             _callbacks(record), action_delay=0.0)
    _run(executor)
    assert record[-1] == ("error",)


def test_stop_reports_completion():
    driver = FakeDriver(FakePage())
    record = []
    callbacks = _callbacks(record)
    executor = TrackExecutor(driver, Track("open | https://x.org/one |"), "s1",
                             callbacks, action_delay=0.0)
    executor.request_stop()
    _run(executor)
    # Java InterruptedException tail: completion with errors=False
    assert record[-1] == ("done", False, "")


def test_track_update_resumes_after_edited_track():
    # Java: onUpdateTrack returns the session's (edited) track; the resume
    # index comes from the NEW track, the loop keeps iterating the OLD one,
    # and matching requires equal markers (M0 stays on the first action).
    driver = FakeDriver(FakePage({"id": {"b": FakeElement()}}))
    record = []
    callbacks = _callbacks(record)
    track = Track("click | id=b |\nwait | 0 |")
    # the edit appends at the end: the first action keeps M0 in both tracks
    new_track = Track("click | id=b |\nwait | 0 |\nclick | id=extra |")
    executor = TrackExecutor(driver, track, "s1", callbacks, action_delay=0.0)
    callbacks.on_update_track = lambda: new_track
    _run(executor)
    # resume index 1 -> old wait still runs; the inserted action never does
    assert record[-1] == ("done", False, "")


def test_track_update_unmatched_action_errors():
    driver = FakeDriver(FakePage({"id": {"b": FakeElement()}}))
    record = []
    callbacks = _callbacks(record)
    track = Track("click | id=b |\nwait | 0 |")
    # the moved action loses its M0 marker -> Java cannot find it
    new_track = Track("open | https://x |\nclick | id=b |")
    executor = TrackExecutor(driver, track, "s1", callbacks, action_delay=0.0)
    callbacks.on_update_track = lambda: new_track
    _run(executor)
    assert record[-1] == ("error",)


def test_listener_exception_is_parse_error():
    driver = FakeDriver(FakePage())
    record = []
    callbacks = _callbacks(record)

    def boom(*args):
        raise ValueError("x")

    callbacks.on_ask_pause = boom
    executor = TrackExecutor(driver, Track("wait | 0 |"), "s1", callbacks, action_delay=0.0)
    _run(executor)
    assert ("error",) in record
