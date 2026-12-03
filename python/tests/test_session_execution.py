"""ExecuteActives integration tests: session actions + track executors.

Uses the fake browser driver from ``test_track_executor`` and the real
``ActiveCoordinator`` with flow offers, mirroring Java's browser-driven
interception flow.
"""

import threading
import time

from migt.engine.active import execute_active_test
from migt.engine.tracks import SNAPSHOT
from migt.proxy.coordinator import ActiveCoordinator
from migt.sessions.model import Session

from test_active_ops import _MSG_TYPES, _exchange
from test_track_executor import FakeDriver, FakeElement, FakePage


def _active_test(name, result, operations, sessions):
    return type("T", (), {
        "name": name, "description": "d", "result": result,
        "sessions": sessions, "operations": operations,
    })()


def _factory(pages_by_session):
    def factory(name, port):
        return FakeDriver(FakePage(pages_by_session[name]))
    return factory


def _session(name, track_raw, port):
    session = Session(name, str(port))
    session.set_track_from_string(track_raw)
    return session


def _run_active(test, coordinator, factory, session_ports, offers_port=None,
                sessions=None):
    """Run on a thread; optionally keep offering a flow on ``offers_port`` so a
    concurrent interception operation can match (Java: the browser generates
    the traffic while ExecuteActives waits on the lock)."""
    holder = []

    def executor():
        holder.append(execute_active_test(
            test, _MSG_TYPES, coordinator, session_ports,
            driver_factory=factory, sessions=sessions, action_delay=0.0,
        ))

    thread = threading.Thread(target=executor)
    thread.start()
    if offers_port is not None:
        exchange = _exchange("GET /target HTTP/1.1\r\nHost: h\r\n\r\n")
        deadline = time.time() + 5
        while thread.is_alive() and time.time() < deadline:
            coordinator.offer(exchange, is_request=True, port=offers_port)
            time.sleep(0.01)
    thread.join(timeout=10)
    assert not thread.is_alive()
    return holder[0]


def teardown_function(function):
    SNAPSHOT["base64"] = ""


# --- assert oracle ------------------------------------------------------------------

def test_assert_only_passes_when_assert_visible():
    coordinator = ActiveCoordinator(_MSG_TYPES)
    elements = {"id": {"go": FakeElement()}}
    test = _active_test(
        "t", "assert_only",
        [{"session": "s1", "action": "start"}], ["s1"],
    )
    outcome = _run_active(
        test, coordinator, _factory({"s1": elements}), {"s1": 8081},
        sessions={"s1": _session("s1", "assert visible | id=go |", 8081)},
    )
    assert outcome.passed is True
    assert outcome.applicable is True


def test_assert_only_fails_when_assert_not_clickable_is_clickable():
    coordinator = ActiveCoordinator(_MSG_TYPES)
    elements = {"id": {"go": FakeElement(clickable=True)}}
    test = _active_test(
        "t", "assert_only",
        [{"session": "s1", "action": "start"}], ["s1"],
    )
    outcome = _run_active(
        test, coordinator, _factory({"s1": elements}), {"s1": 8081},
        sessions={"s1": _session("s1", "assert not clickable | id=go |", 8081)},
    )
    # element found and clickable -> forceResult False
    assert outcome.passed is False


def test_correct_flow_fails_on_track_error():
    coordinator = ActiveCoordinator(_MSG_TYPES)
    # no elements -> the click times out -> onExecuteDone(errors=True)
    test = _active_test(
        "t", "correct flow s1",
        [{"session": "s1", "action": "start"}], ["s1"],
    )
    outcome = _run_active(
        test, coordinator, _factory({"s1": {}}), {"s1": 8081},
        sessions={"s1": _session("s1", "click | id=ghost |", 8081)},
    )
    assert outcome.passed is False
    assert outcome.applicable is True


def test_incorrect_flow_passes_on_track_error():
    coordinator = ActiveCoordinator(_MSG_TYPES)
    test = _active_test(
        "t", "incorrect flow s1",
        [{"session": "s1", "action": "start"}], ["s1"],
    )
    outcome = _run_active(
        test, coordinator, _factory({"s1": {}}), {"s1": 8081},
        sessions={"s1": _session("s1", "click | id=ghost |", 8081)},
    )
    # Java: success = errors (the flow misbehaved as the oracle wants)
    assert outcome.passed is True


def test_result_session_filtering():
    coordinator = ActiveCoordinator(_MSG_TYPES)
    # only s2's outcome counts (resultSession = s2); s1 errors are ignored
    s1 = {}
    s2 = {"id": {"go": FakeElement()}}
    test = _active_test(
        "t", "assert_only flow s2",
        [
            {"session": "s1", "action": "start"},
            {"session": "s2", "action": "start"},
        ], ["s1", "s2"],
    )
    outcome = _run_active(
        test, coordinator, _factory({"s1": s1, "s2": s2}), {"s1": 8081, "s2": 8082},
        sessions={
            "s1": _session("s1", "click | id=ghost |", 8081),  # errors ignored
            "s2": _session("s2", "assert visible | id=go |", 8082),
        },
    )
    assert outcome.passed is True


# --- interception + sessions together -------------------------------------------------

def test_interception_with_running_session():
    coordinator = ActiveCoordinator(_MSG_TYPES)
    test = _active_test(
        "t", "correct",
        [
            {"session": "s1", "action": "start"},
            {
                "message type": "req", "action": "intercept",
                "from session": "s1",
                "message operations": [{"from": "head", "edit": "Host", "in": "edited.org"}],
                "checks": [{"in": "head", "check": "edited.org", "is present": "true"}],
            },
        ], ["s1"],
    )
    holder = []

    def executor():
        holder.append(execute_active_test(
            test, _MSG_TYPES, coordinator, {"s1": 8081},
            driver_factory=_factory({"s1": {}}),
            sessions={"s1": _session("s1", "wait | 0 |", 8081)},
            action_delay=0.0,
        ))

    thread = threading.Thread(target=executor)
    thread.start()
    exchange = _exchange("GET /target HTTP/1.1\r\nHost: h\r\n\r\n")
    deadline = time.time() + 5
    while thread.is_alive() and time.time() < deadline:
        coordinator.offer(exchange, is_request=True, port=8081)
        time.sleep(0.01)
    thread.join(timeout=10)
    assert not thread.is_alive()
    # the interception check passes -> success=True; the clean track completion
    # (errors=False) leaves it untouched
    assert holder[0].passed is True


def test_failing_interception_stops_test():
    coordinator = ActiveCoordinator(_MSG_TYPES)
    test = _active_test(
        "t", "correct",
        [
            {"session": "s1", "action": "start"},
            {
                "message type": "req", "action": "intercept",
                "from session": "s1",
                "checks": [{"in": "head", "check": "nope", "is present": "true"}],
            },
        ], ["s1"],
    )
    outcome = _run_active(
        test, coordinator, _factory({"s1": {}}), {"s1": 8081},
        offers_port=8081,
        sessions={"s1": _session("s1", "wait | 0 |", 8081)},
    )
    assert outcome.passed is False
    assert outcome.applicable is True


# --- session ops state ------------------------------------------------------------------

def test_pause_resume_and_clear_cookies_ops():
    coordinator = ActiveCoordinator(_MSG_TYPES)
    elements = {"id": {"go": FakeElement()}}
    test = _active_test(
        "t", "assert_only",
        [
            {"session": "s1", "action": "start"},
            {"session": "s1", "action": "pause"},
            {"session": "s1", "action": "resume"},
            {"session": "s1", "action": "clear cookies"},
        ], ["s1"],
    )
    outcome = _run_active(
        test, coordinator, _factory({"s1": elements}), {"s1": 8081},
        sessions={"s1": _session("s1", "assert visible | id=go |", 8081)},
    )
    assert outcome.passed is True


def test_undefined_session_in_start_sets_error():
    coordinator = ActiveCoordinator(_MSG_TYPES)
    # session s2 not declared
    test = _active_test(
        "t", "assert_only",
        [{"session": "s2", "action": "start"}], ["s1"],
    )
    outcome = _run_active(test, coordinator, _factory({"s1": {}}), {"s1": 8081})
    assert outcome.applicable is False
    assert "Invalid session name" in outcome.error


def test_save_last_url_via_session_ops():
    coordinator = ActiveCoordinator(_MSG_TYPES)
    elements = {"id": {"go": FakeElement()}}
    test = _active_test(
        "t", "assert_only",
        [
            {"session": "s1", "action": "start"},
            {"session": "s1", "action": "pause"},
            {"session": "s1", "action": "resume"},
            # session operation on a NON-session operation: saves the URL the
            # browser reached into a variable, then an interception check
            # asserting the saved value runs against the offered flow
            {
                "message type": "req", "action": "intercept",
                "from session": "s1",
                "session operations": [
                    {"session": "s1", "save": "last_url", "as": "U"},
                ],
                "checks": [{"in": "url", "check": "/target", "is present": "true"}],
            },
        ], ["s1"],
    )
    outcome = _run_active(
        test, coordinator, _factory({"s1": elements}), {"s1": 8081},
        offers_port=8081,
        sessions={"s1": _session("s1", "open | https://x.org/target |", 8081)},
    )
    assert outcome.passed is True
