"""Negative and rule-level validation tests for the slice 1 parser."""

import json

from migt.errors import ErrorCollector
from migt.language.checks import validate_check
from migt.language.decode_operations import validate_decode_operation
from migt.language.message_types import parse_message_types
from migt.language.operations import validate_operation
from migt.language.test_parser import parse_test_suite


def _one_error(fn, *args) -> str:
    collector = ErrorCollector()
    fn(*args, collector)
    assert not collector.ok, "expected at least one error"
    return collector.errors[0].message


def _no_error(fn, *args) -> None:
    collector = ErrorCollector()
    fn(*args, collector)
    assert collector.ok, collector.format_all()


def check(obj):
    """validate_check with a fixed path."""
    return lambda collector: validate_check(obj, "c", collector)


def decode(obj):
    """validate_decode_operation with a fixed path."""
    return lambda collector: validate_decode_operation(obj, "d", collector)


def operation(obj, is_active=False):
    """validate_operation with a fixed path."""
    return lambda collector: validate_operation(obj, "o", collector, is_active=is_active)


def _suite(**overrides) -> str:
    test = {
        "name": "t",
        "description": "d",
        "position": "p",
        "type": "passive",
        "sessions": ["s1"],
        "operations": [],
    }
    test.update(overrides)
    return json.dumps({"test suite": {"name": "s", "description": "d", "filter messages": True},
                       "tests": [{"test": test}]})


# --- test level -----------------------------------------------------------

def test_missing_required_key():
    raw = json.dumps({"tests": [{"test": {"name": "t", "type": "passive", "operations": []}}]})
    assert 'missing required "sessions"' in _one_error(parse_test_suite, raw)


def test_unknown_test_key():
    assert 'invalid key "bogus" in test' in _one_error(parse_test_suite, _suite(bogus=1))


def test_bad_type_value():
    assert "invalid type definition" in _one_error(parse_test_suite, _suite(type="aggressive"))


def test_bad_result_value():
    assert 'invalid "result"' in _one_error(parse_test_suite, _suite(result="mostly fine"))


def test_result_accepts_assert_only():
    _no_error(parse_test_suite, _suite(result="assert_only"))


def test_empty_sessions_rejected():
    assert '"sessions" must be a non-empty' in _one_error(parse_test_suite, _suite(sessions=[]))


def test_missing_operations():
    assert '"operations" must be an array' in _one_error(parse_test_suite, _suite(operations=None))


def test_unknown_suite_wrapper_key_tolerated():
    # Java parity: Main reads only name/description/filter messages from the
    # suite root and meta; unknown keys are silently ignored (testplan-to-mr
    # emits e.g. a "result" key next to "test suite").
    raw = json.dumps({
        "result": 3,
        "test suite": {"name": "s", "description": "d", "filter messages": True, "extra": 1},
        "tests": [],
    })
    _no_error(parse_test_suite, raw)


def test_filter_messages_required():
    raw = json.dumps({"test suite": {"name": "s", "description": "d"}, "tests": []})
    assert '"filter messages" boolean' in _one_error(parse_test_suite, raw)


def test_wrapper_extra_key_in_test_entry():
    # Java ignores extra keys next to "test" (e.g. a sibling "result").
    raw = json.dumps({"tests": [{"test": {"name": "t", "type": "passive", "sessions": ["s"],
                                         "description": "d", "position": "p", "operations": []},
                                  "result": "whatever"}]})
    _no_error(parse_test_suite, raw)


# --- check level ----------------------------------------------------------

def test_check_requires_in():
    assert '"in" tag cannot be empty' in _one_error(check({"check": "x"}))


def test_check_invalid_in_value():
    assert "invalid in" in _one_error(check({"in": "everywhere", "check": "x"}))


def test_check_requires_selector():
    assert 'must define one of "check"' in _one_error(check({"in": "body"}))


def test_check_unknown_key():
    assert 'invalid key "containsX"' in _one_error(check({"in": "body", "check": "x", "containsX": "y"}))


def test_check_is_present_must_be_bool():
    assert '"is present" must be a boolean' in _one_error(
        check({"in": "body", "check": "x", "is present": "yes"})
    )


def test_check_is_present_accepts_java_string_coercion():
    # org.json.getBoolean coerces "true"/"false"; msg_def.json uses this form.
    _no_error(check({"in": "body", "check": "x", "is present": "true"}))


def test_check_contains_string_or_array():
    _no_error(check({"in": "body", "check": "x", "contains": ["a", "b"]}))
    assert "array values must be strings" in _one_error(
        check({"in": "body", "check": "x", "contains": ["a", 1]})
    )


def test_check_is_in_string_requires_use_variable():
    assert 'requires "use variable"' in _one_error(
        check({"in": "body", "check": "x", "is in": "myvar"})
    )


def test_check_is_in_string_with_use_variable_ok():
    _no_error(check({"in": "body", "check": "x", "use variable": True, "is in": "myvar"}))


# --- decode operation level ----------------------------------------------

def test_decode_unknown_key_tolerated():
    # Java parity: DecodeOperation's key switch has a no-op default, so
    # unknown decode-op keys are silently ignored (real corpora rely on this).
    _no_error(decode({"decode paramX": "a"}))


def test_decode_bad_from():
    assert 'invalid decode operation "from"' in _one_error(decode({"from": "nowhere"}))


def test_decode_bad_encoding():
    assert "invalid encoding" in _one_error(decode({"encodings": ["base85"]}))


def test_decode_param_and_regex_mutually_exclusive():
    assert 'only one of "decode param"' in _one_error(
        decode({"decode param": "a", "decode regex": "b"})
    )


def test_decode_nested_recursion_and_checks():
    _no_error(
        decode(
            {
                "from": "body",
                "decode param": "[^\\r\\n]*",
                "type": "jwt",
                "encodings": ["base64", "url"],
                "decode operations": [{"from": "jwt payload", "decode param": ".", "checks": [
                    {"in": "payload", "check": "$.alg", "is not": "none"}
                ]}],
            }
        )
    )


# --- operation level ------------------------------------------------------

def test_operation_requires_message_type():
    assert 'requires a non-empty "message type"' in _one_error(operation({"checks": []}))


def test_operation_unknown_key_tolerated():
    # Java parity: Operation reads only known keys; unknown op-level keys
    # (emitted by testplan-to-mr, e.g. op-level "check") are silently ignored.
    _no_error(operation({"message type": "MT", "zzz": 1}))


def test_passive_operation_ignores_active_keys():
    _no_error(operation({"message type": "MT", "action": "intercept", "then": "drop"}))


def test_active_session_operation_needs_no_message_type():
    # Java Operation ctor: {"session", "action"} in an active test returns
    # immediately — "message type" is never read. Every active test in the
    # mig SPID/CIE corpus starts with such an operation.
    _no_error(operation({"session": "s1-logout", "action": "start"}, is_active=True))
    _no_error(operation({"session": "s1", "action": "stop"}, is_active=True))


def test_active_session_operation_bad_action():
    assert 'session operation "action" must be a string' in _one_error(
        operation({"session": "s1", "action": 3}, is_active=True)
    )


def test_passive_session_operation_still_needs_message_type():
    # Java: the session-op early return only happens for active tests.
    assert 'requires a non-empty "message type"' in _one_error(
        operation({"session": "s1", "action": "start"})
    )


def test_active_operation_bad_action():
    assert 'invalid operation "action"' in _one_error(
        operation({"message type": "MT", "action": "zap"}, is_active=True)
    )


def test_active_operation_bad_then():
    assert 'invalid operation "then"' in _one_error(
        operation({"message type": "MT", "action": "intercept", "then": "explode"}, is_active=True)
    )


# --- msg_def level --------------------------------------------------------

def test_msg_def_requires_checks():
    raw = json.dumps({"message_types": [{"name": "M", "is request": True}]})
    assert 'no checks or regex found' in _one_error(parse_message_types, raw)


def test_msg_def_requires_is_request():
    raw = json.dumps({"message_types": [{"name": "M", "checks": []}]})
    assert '"is request" boolean' in _one_error(parse_message_types, raw)


def test_msg_def_invalid_json():
    assert "invalid JSON" in _one_error(parse_message_types, "{not json")
