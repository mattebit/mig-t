"""End-to-end passive execution of the headless fixtures (Java App.java parity)."""

import json
from pathlib import Path

import pytest

from migt.engine.passive import run_suite
from migt.errors import ErrorCollector
from migt.language.message_types import parse_message_types
from migt.language.test_parser import parse_test_suite
from migt.messages.http_message import HttpExchange

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "headless"


@pytest.fixture(scope="module")
def msg_types():
    return parse_message_types(
        (FIXTURES / "msg_def.json").read_text(encoding="utf-8"), ErrorCollector()
    )


@pytest.fixture(scope="module")
def exchanges():
    # App.buildEntityConfigurationMessage parity
    jwt = (FIXTURES / "openid-federation").read_text(encoding="utf-8").strip()
    req = "\r\n".join([
        "GET /.well-known/openid-federation HTTP/1.1",
        "Host: relying-party.org:8001",
        "Accept: */*",
    ]) + "\r\n\r\n"
    resp = "\r\n".join([
        "HTTP/1.1 200 OK",
        "Content-Type: application/entity-statement+jwt",
    ]) + "\r\n\r\n" + jwt
    url = "https://relying-party.org:8001/.well-known/openid-federation"
    return [HttpExchange.from_raw(
        request=req.encode(), response=resp.encode(),
        host="relying-party.org", port=8001, protocol="https", request_url=url,
    )]


def _run(name, msg_types, exchanges):
    suite = parse_test_suite(
        (FIXTURES / "tests" / name).read_text(encoding="utf-8"), ErrorCollector()
    )
    return run_suite(suite, msg_types, exchanges)


def test_presence_suite_passes(msg_types, exchanges):
    outcomes = _run("test_presence.json", msg_types, exchanges)
    assert len(outcomes) == 1
    outcome = outcomes[0]
    assert outcome.passed is True, outcome.result_string or outcome.error
    assert outcome.applicable is True
    assert outcome.matched_total == 1


def test_exp_presence_suite_passes(msg_types, exchanges):
    outcomes = _run("test_exp_presence.json", msg_types, exchanges)
    assert len(outcomes) == 1
    outcome = outcomes[0]
    assert outcome.passed is True, outcome.result_string or outcome.error
    assert outcome.matched_total == 1


def test_unmatched_operation_fails_not_applicable(msg_types, exchanges):
    raw = json.dumps({
        "test suite": {"name": "s", "description": "d", "filter messages": True},
        "tests": [{"test": {
            "name": "no match", "description": "d", "position": "p",
            "type": "passive", "sessions": ["s1"],
            "operations": [{"message type": "Token request"}],
        }}],
    })
    suite = parse_test_suite(raw, ErrorCollector())
    outcomes = run_suite(suite, msg_types, exchanges)
    outcome = outcomes[0]
    # Java: unmatched op keeps applicable=False -> test fails, not applicable
    assert outcome.passed is False
    assert outcome.applicable is False
    assert outcome.matched_total == 0
