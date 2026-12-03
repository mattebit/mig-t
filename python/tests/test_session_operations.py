"""Tests for session-operation parsing (Java SessionOperation)."""

import pytest

from migt.errors import MIGTRuntimeError
from migt.language.session_operations import (
    SessOperationAction,
    SessOperationTarget,
    parse_range,
    parse_session_operation,
    parse_session_operations,
)


def test_parse_save_last_url():
    sop = parse_session_operation({"session": "s1", "save": "last_url", "as": "V"})
    assert sop.action is SessOperationAction.SAVE
    assert sop.target is SessOperationTarget.LAST_URL
    assert sop.from_session == "s1"
    assert sop.as_ == "V"


def test_parse_save_elem_parent():
    sop = parse_session_operation({"save": "last_click.elem.parent", "as": "X"})
    assert sop.target is SessOperationTarget.LAST_CLICK_ELEM_PARENT


def test_parse_save_last_open_elem_no_parent():
    # Java: last_open.elem.parent has no case -> parsing error
    with pytest.raises(MIGTRuntimeError, match="invalid target"):
        parse_session_operation({"save": "last_open.elem.parent", "as": "X"})
    assert parse_session_operation({"save": "last_open.elem", "as": "X"}).target \
        is SessOperationTarget.LAST_OPEN_ELEM


def test_parse_insert():
    sop = parse_session_operation({"session": "s", "insert": "$track_part$", "at": "ML"})
    assert sop.action is SessOperationAction.INSERT
    assert sop.what == "$track_part$"
    assert sop.at == "ML"


def test_parse_mark():
    sop = parse_session_operation({"mark": "last_action", "name": "MK"})
    assert sop.action is SessOperationAction.MARKER
    assert sop.target is SessOperationTarget.LAST_ACTION
    assert sop.mark_name == "MK"


def test_parse_remove_without_range():
    sop = parse_session_operation({"remove": "MD"})
    assert sop.action is SessOperationAction.REMOVE
    assert sop.at == "MD"


def test_parse_remove_uses_at_key_when_present():
    sop = parse_session_operation({"remove": "MD", "at": "MK"})
    assert sop.at == "MK"  # Java: fallback only when at is empty


def test_parse_range_brackets():
    assert parse_range("[M0,ML]") == (True, True, "M0", "ML")
    assert parse_range("(M0,ML)") == (False, False, "M0", "ML")
    assert parse_range("[M0,ML)") == (True, False, "M0", "ML")


def test_parse_range_invalid():
    with pytest.raises(MIGTRuntimeError, match="invalid range"):
        parse_range("M0,ML")
    with pytest.raises(MIGTRuntimeError, match="invalid range"):
        parse_range("[M0 ML]")


def test_parse_unknown_key_raises():
    with pytest.raises(MIGTRuntimeError, match="Unexpected value: bogus"):
        parse_session_operation({"bogus": 1})


def test_parse_operations_list_and_none():
    assert parse_session_operations({"checks": []}) is None
    ops = parse_session_operations({
        "session operations": [
            {"session": "s1", "save": "track", "as": "T"},
            {"session": "s1", "insert": "$T$", "at": "M0"},
        ],
    })
    assert ops[0].target is SessOperationTarget.TRACK
    assert ops[1].action is SessOperationAction.INSERT
