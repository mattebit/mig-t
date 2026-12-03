"""Unit tests for check evaluation, decode pipeline, JWT and JSONPath."""

import base64
import json

import pytest

from migt.checks.evaluator import Check
from migt.domain.variables import Var
from migt.errors import MIGTRuntimeError
from migt.language.jsonpath import JSONPathNotFound, read
from migt.messages.http_message import HttpExchange
from migt.operations.decode import decode, encode
from migt.operations.jwt_model import JWT


def _exchange(request: str, response: str) -> HttpExchange:
    return HttpExchange.from_raw(request.encode(), response.encode())


# --- check evaluation over HTTP -------------------------------------------

def test_head_contains_check():
    msg = _exchange(
        "GET /auth HTTP/1.1\r\nHost: a.org\r\n\r\n",
        "HTTP/1.1 200 OK\r\nLocation: /cb?state=abc\r\n\r\n",
    )
    check = Check({"in": "head", "check param": "Location", "contains": "state"})
    assert check.execute_http(msg, False, []) is True
    assert check.applicable is True


def test_url_check_is_present():
    msg = _exchange(
        "GET /.well-known/openid-federation HTTP/1.1\r\nHost: a.org\r\n\r\n",
        "HTTP/1.1 200 OK\r\n\r\n",
    )
    check = Check({"in": "url", "check": "/.well-known/openid-federation", "is present": "true"})
    assert check.execute_http(msg, True, []) is True


def test_url_param_check():
    msg = _exchange(
        "GET /auth?response_type=code&x=1 HTTP/1.1\r\nHost: a.org\r\n\r\n",
        "HTTP/1.1 200 OK\r\n\r\n",
    )
    check = Check({"in": "url", "check param": "response_type", "is": "code"})
    assert check.execute_http(msg, True, []) is True


def test_head_param_is_not():
    msg = _exchange(
        "GET / HTTP/1.1\r\nHost: a.org\r\nAlg: RS256\r\n\r\n",
        "HTTP/1.1 200 OK\r\n\r\n",
    )
    check = Check({"in": "head", "check param": "Alg", "is not": "none"})
    assert check.execute_http(msg, True, []) is True
    check2 = Check({"in": "head", "check param": "Alg", "is": "none"})
    assert check2.execute_http(msg, True, []) is False


def test_body_check_regex():
    msg = _exchange(
        "POST / HTTP/1.1\r\nHost: a.org\r\n\r\nusername=me",
        "HTTP/1.1 200 OK\r\n\r\n",
    )
    check = Check({"in": "body", "check regex": "username", "is present": "true"})
    assert check.execute_http(msg, True, []) is True


def test_check_param_over_body_rejected():
    msg = _exchange("POST / HTTP/1.1\r\nHost: a.org\r\n\r\nbody", "HTTP/1.1 200 OK\r\n\r\n")
    check = Check({"in": "body", "check param": "x", "is present": "true"})
    with pytest.raises(MIGTRuntimeError):
        check.execute_http(msg, True, [])


def test_empty_section_is_not_present():
    msg = _exchange("GET / HTTP/1.1\r\nHost: a.org\r\n\r\n", "HTTP/1.1 200 OK\r\n\r\n")
    check = Check({"in": "body", "check": "anything", "is present": "true"})
    # empty section: Java returns op == IS_NOT_PRESENT
    assert check.execute_http(msg, True, []) is False


# --- JSONPath ---------------------------------------------------------------

def test_jsonpath_simple_and_wildcard():
    assert read('{"alg": "RS256"}', "$.alg") == "RS256"
    assert read('{"a": {"b": [1, 2]}}', "$.a.b[1]") == 2
    assert read('{"a": [7, 8]}', "$.a[*]") == [7, 8]  # jayway returns the list
    with pytest.raises(JSONPathNotFound):
        read('{"a": 1}', "$.b")


# --- decode pipeline ---------------------------------------------------------

def test_decode_base64_url_chain():
    raw = base64.b64encode("grant_type=client_credentials".encode()).decode()
    assert decode(["base64", "url"], raw) == "grant_type=client_credentials"


def test_decode_empty():
    assert decode(["base64"], "") == ""


def test_encode_url():
    assert encode(["url"], "a b+c") == "a+b%2Bc"


# --- JWT ---------------------------------------------------------------------

def _make_jwt(payload: dict) -> tuple[str, JWT]:
    def b64(obj):
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")

    header = {"alg": "RS256"}
    token = f"{b64(header)}.{b64(payload)}.c2ln"
    jwt = JWT()
    jwt.parse(token)
    return token, jwt


def test_jwt_parse_sections():
    token, jwt = _make_jwt({"iss": "https://rp.org", "exp": 123})
    assert json.loads(jwt.header) == {"alg": "RS256"}
    assert json.loads(jwt.payload)["iss"] == "https://rp.org"
    assert jwt.signature == "c2ln"
    built = jwt.build()
    assert built.split(".")[0] == token.split(".")[0]


def test_jwt_invalid_rejected():
    jwt = JWT()
    with pytest.raises(MIGTRuntimeError):
        jwt.parse("not-a-jwt")


# --- checks inside decode ops (execute_json) ---------------------------------

def test_execute_json_payload_check():
    _, jwt = _make_jwt({"exp": 1700000000})
    check = Check({"in": "payload", "check": "$.exp", "is present": "true"})
    assert check.execute_json(jwt.sections(), []) is True


def test_execute_json_path_not_found_is_not_present():
    _, jwt = _make_jwt({"iss": "x"})
    check = Check({"in": "payload", "check": "$.exp", "is present": "true"})
    assert check.execute_json(jwt.sections(), []) is False
    check2 = Check({"in": "payload", "check": "$.exp", "is present": "false"})
    assert check2.execute_json(jwt.sections(), []) is True


def test_execute_json_is_in():
    _, jwt = _make_jwt({"metadata": {"federation_entity": ["a", "b"]}})
    check = Check({"in": "payload", "check": "$.metadata.federation_entity",
                   "contains": ["a", "b"]})
    assert check.execute_json(jwt.sections(), []) is True
