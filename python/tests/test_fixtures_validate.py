"""Validation of the checked-in headless testdata fixtures."""

from pathlib import Path

from migt.errors import ErrorCollector
from migt.language.message_types import parse_message_types
from migt.language.test_parser import parse_test_suite

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "headless"


def _errors(fn, *args) -> ErrorCollector:
    collector = ErrorCollector()
    fn(*args, collector)
    return collector


def test_msg_def_parses_cleanly():
    errors = _errors(parse_message_types, (FIXTURES / "msg_def.json").read_text(encoding="utf-8"))
    assert errors.ok, errors.format_all()


def test_both_headless_suites_validate_cleanly():
    for name in ("test_presence.json", "test_exp_presence.json"):
        errors = _errors(parse_test_suite, (FIXTURES / "tests" / name).read_text(encoding="utf-8"))
        assert errors.ok, f"{name}:\n{errors.format_all()}"


def test_suite_model_fields():
    suite = parse_test_suite(
        (FIXTURES / "tests" / "test_presence.json").read_text(encoding="utf-8"), ErrorCollector()
    )
    assert suite.name == "Single test"
    assert suite.filter_messages is True
    assert len(suite.tests) == 1
    test = suite.tests[0]
    assert test.name == "Entity configuration JWT alg is not none"
    assert test.type == "passive"
    assert test.sessions == ["s1"]
    assert test.result == "correct flow s1"
    assert len(test.operations) == 1


def test_msg_def_model_fields():
    types = parse_message_types(
        (FIXTURES / "msg_def.json").read_text(encoding="utf-8"), ErrorCollector()
    )
    names = [t.name for t in types]
    assert "Entity Configuration response RP" in [t.response_name for t in types]
    assert "Authentication request" in names
    assert types[0].is_request is True
