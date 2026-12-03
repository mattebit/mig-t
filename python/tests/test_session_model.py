"""Tests for the Session model and executeSessionOps (Java ports)."""

import pytest

from migt.domain.variables import Var
from migt.errors import MIGTRuntimeError
from migt.language.session_operations import (
    parse_session_operation,
    parse_session_operations,
)
from migt.language.track import SessAction, SessionTrackAction, Track
from migt.messages.http_message import HttpExchange
from migt.sessions.model import Session
from migt.sessions.operations import execute_session_ops, find_parent_div


def _session_with_track(raw: str = "open | https://x | \nclick | id=a | \nwait | 1 |") -> Session:
    session = Session(name="s1")
    session.set_track_from_string(raw)
    return session


def _click(name: str = "a") -> SessionTrackAction:
    return SessionTrackAction.parse(f"click | id={name} |")


# --- Session model -------------------------------------------------------------------

def test_session_defaults():
    session = Session(name="s1")
    assert session.port == "8080"  # Java default
    assert session.track.actions == []
    assert session.last_action is None


def test_add_message_filter():
    session = _session_with_track()
    request = b"GET /logo.png HTTP/1.1\r\nHost: x\r\n\r\n"
    response = b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n"
    exchange = HttpExchange.from_raw(request=request, response=response)
    assert session.add_message(exchange, filter_assets=True) is None
    assert session.messages == []
    # unfiltered: kept
    assert session.add_message(exchange, filter_assets=False) is exchange
    assert len(session.messages) == 1


def test_add_message_keeps_html():
    session = _session_with_track()
    request = b"GET /login.html HTTP/1.1\r\nHost: x\r\n\r\n"
    response = b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n"
    assert session.add_message(HttpExchange.from_raw(request=request, response=response),
                               filter_assets=True) is not None


# --- find_parent_div ------------------------------------------------------------------

def test_find_parent_div_cuts_at_div():
    elem = "xpath=/html/body/div[2]/form/input"
    assert find_parent_div(elem) == "xpath=/html/body/div"


def test_find_parent_div_no_div_returns_input():
    assert find_parent_div("xpath=/html/body/input") == "xpath=/html/body/input"


def test_find_parent_div_bad_input():
    with pytest.raises(MIGTRuntimeError, match="finding parent div"):
        find_parent_div("no-equals-sign")


# --- executeSessionOps ----------------------------------------------------------------

def test_save_last_url():
    session = _session_with_track()
    session.last_url = "https://x.org/home"
    ops = parse_session_operations({
        "session operations": [{"session": "s1", "save": "last_url", "as": "U"}],
    })
    vars = execute_session_ops(ops, lambda n: session, [])
    assert vars[0].name == "U"
    assert vars[0].value == "https://x.org/home"


def test_save_last_action_elem_and_parent():
    session = _session_with_track()
    session.last_action = _click("btn")
    ops = parse_session_operations({
        "session operations": [
            {"session": "s1", "save": "last_action.elem", "as": "E"},
            {"session": "s1", "save": "last_action", "as": "A"},
        ],
    })
    vars = execute_session_ops(ops, lambda n: session, [])
    assert vars[0].value == "id=btn"
    assert vars[1].value == "click | id=btn |"


def test_save_last_action_without_npe_state_errors():
    session = _session_with_track()  # last_* unset: Java NPE
    ops = parse_session_operations({
        "session operations": [{"session": "s1", "save": "last_action.elem", "as": "E"}],
    })
    with pytest.raises(MIGTRuntimeError):
        execute_session_ops(ops, lambda n: session, [])


def test_save_track_range():
    session = _session_with_track()  # M0..ML covers 3 actions
    ops = parse_session_operations({
        "session operations": [{"session": "s1", "save": "track", "as": "T", "range": "[M0,ML]"}],
    })
    vars = execute_session_ops(ops, lambda n: session, [])
    assert vars[0].value == (
        "open | https://x |\nclick | id=a |\nwait | 1 |\n"
    )


def test_save_all_assert():
    session = _session_with_track()
    session.track.actions[1] = SessionTrackAction.parse("assert click | id=a |")
    ops = parse_session_operations({
        "session operations": [{"session": "s1", "save": "all_assert", "as": "A"}],
    })
    vars = execute_session_ops(ops, lambda n: session, [])
    # Java quirk: assert-element-less actions serialize bare; assert click keeps elem
    assert vars[0].value == "click | id=a |\n"


def test_insert_with_vars():
    session = _session_with_track()
    ops = parse_session_operations({
        "session operations": [
            {"session": "s1", "insert": "open | $URL$ |", "at": "M0"},
        ],
    })
    vars = execute_session_ops(ops, lambda n: session, [Var("URL", "https://injected.org")])
    assert session.track.actions[0].action is SessAction.OPEN
    assert session.track.actions[0].elem == "https://injected.org"
    assert vars is not None


def test_mark_last_action():
    session = _session_with_track()
    session.last_action = _click("a")
    ops = parse_session_operations({
        "session operations": [{"session": "s1", "mark": "last_action", "name": "MK"}],
    })
    execute_session_ops(ops, lambda n: session, [])
    assert "MK" in [m.name for m in session.track.actions[1].markers]


def test_mark_track_target_invalid():
    session = _session_with_track()
    ops = parse_session_operations({
        "session operations": [{"session": "s1", "mark": "track", "name": "MK"}],
    })
    with pytest.raises(MIGTRuntimeError, match="Invalid session operation target"):
        execute_session_ops(ops, lambda n: session, [])


def test_remove_by_marker():
    session = _session_with_track()
    session.track.mark(session.track.actions[1], "MD")
    ops = parse_session_operations({
        "session operations": [{"session": "s1", "remove": "MD"}],
    })
    execute_session_ops(ops, lambda n: session, [])
    assert len(session.track.actions) == 2


def test_remove_range():
    session = _session_with_track()
    ops = parse_session_operations({
        "session operations": [
            {"session": "s1", "remove": "MD", "range": "[M0,ML)"},
        ],
    })
    execute_session_ops(ops, lambda n: session, [])
    assert len(session.track.actions) == 1
    assert session.track.actions[0].action is SessAction.WAIT


def test_undefined_session_errors():
    session = _session_with_track()
    ops = parse_session_operations({
        "session operations": [{"session": "ghost", "save": "last_url", "as": "U"}],
    })
    with pytest.raises(MIGTRuntimeError):
        execute_session_ops(ops, lambda n: (_ for _ in ()).throw(MIGTRuntimeError("Undefined session")), [])
