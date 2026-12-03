"""Message operations, edit operations and HttpExchange mutations (Java parity)."""

import json

import pytest

from migt.domain.variables import Var
from migt.errors import MIGTRuntimeError
from migt.language.jsonpath import JSONPathNotFound
from migt.language.message_types import MessageType
from migt.messages.http_message import HttpExchange
from migt.operations.decode import DecodeAPI
from migt.operations.edit_ops import EditOperation, edit_json
from migt.operations.message_edits import MessageOperation, generate_csrf_poc
from migt.engine.passive import run_suite


def _exchange(request="GET /a?x=1&y=2 HTTP/1.1\r\nHost: h.org\r\n\r\n",
              response="HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n\r\nbody"):
    return HttpExchange.from_raw(request.encode(), response.encode())


class _API:
    """Minimal Operation_API duck-type (message + direction + vars)."""

    def __init__(self, message, is_request=True, vars=None):
        self.message = message
        self.is_request = is_request
        self.vars = vars if vars is not None else []


# --- HttpExchange mutations ---------------------------------------------------

def test_build_message_refreshes_content_length():
    msg = _exchange("POST / HTTP/1.1\r\nContent-Length: 99\r\n\r\nold-body")
    msg.edit_body_regex(True, "old", "much-longer-body")
    raw = msg.get_message(True)
    assert b"Content-Length: 21" in raw  # replaceFirst: "old-body" -> "much-longer-body-body"
    assert raw.endswith(b"much-longer-body-body")


def test_build_message_drops_content_length_when_body_empty():
    msg = _exchange("POST / HTTP/1.1\r\nContent-Length: 3\r\n\r\nabc")
    msg.set_body(True, b"")
    raw = msg.get_message(True)
    assert b"Content-Length" not in raw


def test_edit_head_param_writes_verbatim_and_raises_when_missing():
    msg = _exchange()
    msg.edit_head_param(True, "Host", "other.org")
    assert msg.get_head_param(True, "Host") == "other.org"
    with pytest.raises(MIGTRuntimeError):
        msg.edit_head_param(True, "Nope", "x")


def test_add_head_parameter_appends_to_existing_line_java_bug():
    msg = _exchange("GET / HTTP/1.1\r\nHost: h\r\nAccept: */*\r\n\r\n")
    msg.add_head_parameter(True, "Accept", "*/*")
    # Java appends the raw value to the whole header line (no "name:" prefix):
    # "Accept: */*" + "*/*" -> "Accept: */**/*"
    assert "Accept: */**/*" in msg.get_headers(True)


def test_add_head_parameter_new_line():
    msg = _exchange()
    msg.add_head_parameter(True, "X-New", "val")
    assert msg.get_head_param(True, "X-New") == "val"


def test_remove_head_parameter():
    msg = _exchange()
    msg.remove_head_parameter(True, "Host")
    assert msg.get_head_param(True, "Host") == ""


def test_add_body_creates_body_with_offset_marker():
    msg = _exchange()  # no request body
    msg.add_body(True, "data")
    assert msg.has_body(True)
    assert msg.get_body_str(True) == "data"


def test_url_param_edits_last_occurrence_and_refresh_headers():
    msg = _exchange("GET /a?x=1&y=2&x=3 HTTP/1.1\r\nHost: h.org\r\n\r\n")
    msg.request_url = "https://h.org/a?x=1&y=2&x=3"
    msg.edit_url_param("x", "9")
    assert "x=9" in msg.request_url
    # last occurrence replaced, not the first
    assert "x=1&y=2&x=9" in msg.request_url
    # request line + Host refreshed through updateHeadersWHurl
    assert msg.headers_req[0].startswith("GET /a?")
    assert msg.headers_req[1] == "Host: h.org"


def test_add_url_param_concatenates_existing_value():
    msg = _exchange()
    msg.request_url = "https://h.org/a?x=1"
    msg.add_url_param("x", "&more")
    assert "x=1%26more" in msg.request_url


def test_remove_url_param_raises_when_missing():
    msg = _exchange()
    msg.request_url = "https://h.org/a?x=1"
    msg.remove_url_param("x")
    with pytest.raises(MIGTRuntimeError):
        msg.remove_url_param("x")


# --- MessageOperation ----------------------------------------------------------

def test_message_op_save_head_param_into_var():
    mop = MessageOperation({"from": "head", "save": "Host", "as": "host_var"})
    api = _API(_exchange())
    mop.execute(api, api.vars)
    assert mop.applicable is True
    assert api.vars[0].name == "host_var"
    assert api.vars[0].get_value_string() == "h.org"


def test_message_op_save_url_param_url_decode_flag():
    msg = _exchange("GET /a?x=a%20b HTTP/1.1\r\nHost: h\r\n\r\n")
    msg.request_url = "https://h/a?x=a%20b"
    api = _API(msg)
    MessageOperation({"from": "url", "save": "x", "as": "v"}).execute(api, api.vars)
    assert api.vars[0].get_value_string() == "a b"
    MessageOperation({"from": "url", "save": "x", "as": "raw", "url decode": "false"}).execute(api, api.vars)
    assert api.vars[1].get_value_string() == "a%20b"


def test_message_op_add_with_use_variable():
    mop = MessageOperation({"from": "head", "add": "X-Auth", "use": "token"})
    api = _API(_exchange(), vars=[Var("token", "secret")])
    mop.execute(api, api.vars)
    assert mop.applicable is True
    assert msg_header(api.message, "X-Auth") == "secret"


def msg_header(message, name):
    return message.get_head_param(True, name)


def test_message_op_remove_parameter_url():
    mop = MessageOperation({"from": "url", "remove parameter": "y"})
    api = _API(_exchange("GET /a?x=1&y=2 HTTP/1.1\r\nHost: h\r\n\r\n"))
    mop.execute(api, api.vars)
    assert "y=2" not in api.message.headers_req[0]
    assert "x=1" in api.message.headers_req[0]


def test_message_op_edit_body_param():
    msg = _exchange("POST / HTTP/1.1\r\nContent-Length: 11\r\n\r\nuser=alice&x=1")
    mop = MessageOperation({"from": "body", "edit": "user", "in": "bob"})
    api = _API(msg)
    mop.execute(api, api.vars)
    # Java editMessageParam with isBodyRegex=true replaces the literal text:
    # "user=alice&x=1" -> "bob=alice&x=1" (the param name itself is replaced)
    assert api.message.get_body_str(True) == "bob=alice&x=1"


def test_message_op_edit_regex_body_replaces_all():
    msg = _exchange("POST / HTTP/1.1\r\n\r\naaa")
    mop = MessageOperation({"from": "body", "edit regex": "a", "in": "b"})
    api = _API(msg)
    mop.execute(api, api.vars)
    assert api.message.get_body_str(True) == "bbb"


def test_message_op_add_url_no_match_empties_request_line_java_bug():
    mop = MessageOperation({"from": "url", "add": "zzz", "in": "9"})
    api = _API(_exchange("GET /a?x=1 HTTP/1.1\r\nHost: h\r\n\r\n"))
    mop.execute(api, api.vars)
    assert mop.applicable is True
    assert api.message.headers_req[0] == ""  # Java bug preserved


def test_message_op_unknown_key_raises_java_message():
    with pytest.raises(MIGTRuntimeError) as exc:
        MessageOperation({"nope": "x"})
    assert 'Message operation key " nope" not valid' in str(exc.value)


def test_message_op_missing_variable_not_applicable():
    mop = MessageOperation({"from": "head", "add": "X", "use": "missing"})
    api = _API(_exchange())
    mop.execute(api, api.vars)
    assert mop.applicable is False


def test_message_op_generate_poc_writes_file(tmp_path):
    out = tmp_path / "poc.html"
    msg = _exchange(
        "POST /login HTTP/1.1\r\nContent-Type: application/x-www-form-urlencoded\r\n"
        "Content-Length: 11\r\n\r\nuser=alice&x=1"
    )
    mop = MessageOperation({
        "type": "generate_poc", "template": "csrf", "output_path": str(out),
    })
    api = _API(msg)
    mop.execute(api, api.vars)
    assert mop.applicable is True
    content = out.read_text(encoding="utf-8")
    assert "<form" in content and "action=" in content and "user" in content


def test_generate_csrf_poc_get_uses_query_params():
    msg = _exchange("GET /login?u=a&p=b HTTP/1.1\r\nHost: h\r\n\r\n")
    msg.request_url = "https://h/login?u=a&p=b"
    poc = generate_csrf_poc(msg)
    assert "action=" in poc and "u" in poc and "p" in poc


# --- edit_json (Tools.editJson) --------------------------------------------------

PAYLOAD = '{"iss": "x", "exp": 5}'


def test_edit_json_edit_and_reorder_insensitive():
    out = edit_json("edit", PAYLOAD, "$.iss", [], "", "y")
    assert json.loads(out) == {"iss": "y", "exp": 5}


def test_edit_json_add_empty_value_is_null():
    content = '{"metadata": {"alg": "RS256"}}'
    out = edit_json("add", content, "$.metadata", [], "", "", new_key="kid")
    doc = json.loads(out)
    assert doc["metadata"]["kid"] is None


def test_edit_json_remove():
    out = edit_json("remove", PAYLOAD, "$.exp", [], "", "")
    assert json.loads(out) == {"iss": "x"}


def test_edit_json_save_keeps_original_content():
    vars_out = []
    out = edit_json("save", PAYLOAD, "$.iss", vars_out, "v", "")
    assert out == PAYLOAD  # Java returns the unmodified content for SAVE
    assert vars_out[0].get_value_string() == "x"


def test_edit_json_path_not_found():
    with pytest.raises(JSONPathNotFound):
        edit_json("edit", PAYLOAD, "$.missing", [], "", "y")
    with pytest.raises(JSONPathNotFound):
        edit_json("remove", PAYLOAD, "$.missing", [], "", "")


# --- EditOperation (HTTP mode) ----------------------------------------------------

def test_edit_op_head_edit():
    api = _API(_exchange())
    eop = EditOperation({"from": "head", "edit": "Host", "value": "new.org"})
    eop.execute(api, api.vars)
    assert eop.applicable is True
    assert api.message.get_head_param(True, "Host") == "new.org"


def test_edit_op_body_edit_regex_and_add():
    api = _API(_exchange("POST / HTTP/1.1\r\n\r\nabc"))
    EditOperation({"from": "body", "edit regex": "b", "value": "X"}).execute(api, api.vars)
    assert api.message.get_body_str(True) == "aXc"
    EditOperation({"from": "body", "add": "value", "value": "!"}).execute(api, api.vars)
    assert api.message.get_body_str(True) == "aXc!"


def test_edit_op_url_edit_param():
    api = _API(_exchange())
    api.message.request_url = "https://h/a?x=1"
    EditOperation({"from": "url", "edit": "x", "value": "z"}).execute(api, api.vars)
    assert "x=z" in api.message.request_url
    assert api.message.headers_req[0].startswith("GET /a?")


def test_edit_op_encode_head_value():
    api = _API(_exchange())
    eop = EditOperation({"from": "head", "encode": "Host", "encodings": ["base64", "url"]})
    eop.execute(api, api.vars)
    assert eop.applicable is True
    expected_host = "aC5vcmc%3D"  # base64("h.org") then url encode ("=" -> %3D)
    assert api.message.get_head_param(True, "Host") == expected_host


def test_edit_op_encode_without_encodings_rejected():
    with pytest.raises(MIGTRuntimeError):
        EditOperation({"from": "head", "encode": "Host"})


def test_edit_op_use_variable_resolution():
    api = _API(_exchange(), vars=[Var("val", "secret")])
    eop = EditOperation({"from": "head", "edit": "Host", "use": "val"})
    eop.execute(api, api.vars)
    assert api.message.get_head_param(True, "Host") == "secret"


# --- EditOperation (decode-op modes) -----------------------------------------------

def test_edit_op_txt_inside_decode_op():
    api = DecodeAPI(txt="hello world", type="none")
    eop = EditOperation({"txt edit": "world", "value": "there"})
    eop.execute(api, [])
    assert eop.applicable is True
    assert api.txt == "hello there"


def test_edit_op_txt_save():
    api = DecodeAPI(txt="token=abc", type="none")
    vars_out: list[Var] = []
    EditOperation({"txt save": "abc", "as": "tok"}).execute(api, vars_out)
    assert vars_out[0].get_value_string() == "abc"


def test_edit_op_jwt_payload_edit():
    from migt.operations.jwt_model import JWT

    jwt = JWT()
    jwt.parse("eyJhbGciOiJSUzI1NiJ9.eyJpc3MiOiJ4In0.c2ln")
    api = DecodeAPI(jwt=jwt, type="jwt")
    eop = EditOperation({"jwt from": "payload", "jwt edit": "$.iss", "value": "y"})
    eop.execute(api, [])
    assert eop.applicable is True
    assert json.loads(jwt.payload) == {"iss": "y"}


def test_edit_op_jwt_path_not_found_not_applicable():
    from migt.operations.jwt_model import JWT

    jwt = JWT()
    jwt.parse("eyJhbGciOiJSUzI1NiJ9.eyJpc3MiOiJ4In0.c2ln")
    api = DecodeAPI(jwt=jwt, type="jwt")
    eop = EditOperation({"jwt from": "payload", "jwt edit": "$.nope", "value": "y"})
    eop.execute(api, [])
    assert eop.applicable is False
    assert eop.result is False


# --- end-to-end through the passive engine ----------------------------------------

def test_engine_runs_message_ops_before_checks():
    from migt.language.test_parser import TestSuite
    from migt.errors import ErrorCollector
    from migt.language.test_parser import parse_test_suite

    suite_json = json.dumps({
        "test suite": {"name": "s", "description": "d", "filter messages": True},
        "tests": [{"test": {
            "name": "msg ops", "description": "d", "position": "p",
            "type": "passive", "sessions": ["s1"],
            "operations": [{
                "message type": "req",
                "message operations": [
                    {"from": "head", "add": "X-Injected", "in": "marker"},
                    {"from": "body", "edit": "user", "in": "bob"},
                ],
                "checks": [
                    {"in": "head", "check param": "X-Injected", "is": "marker"},
                ],
            }],
        }}],
    })
    suite = parse_test_suite(suite_json, ErrorCollector())
    msg_type = MessageType(
        name="req", is_request=True,
        checks=[{"in": "url", "check": "/a", "is present": "true"}],
    )
    exchange = _exchange("POST /a HTTP/1.1\r\nHost: h\r\nContent-Length: 10\r\n\r\nuser=alice")
    outcomes = run_suite(suite, [msg_type], [exchange])
    assert outcomes[0].passed is True, outcomes[0].result_string or outcomes[0].error
    # the edit really happened on the exchange before checks ran. Java's
    # editMessageParam(isBodyRegex=true) replaces the literal param name text,
    # so "user=alice" became "bob=alice".
    assert exchange.get_body_str(True) == "bob=alice"
