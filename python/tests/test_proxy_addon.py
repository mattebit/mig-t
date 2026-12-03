"""Proxy transport layer tests using duck-typed mitmproxy fakes.

mitmproxy is not installed in this environment (offline constraint), so the
fakes replicate the exact attribute surface the adapter consumes:
``method``/``path``/``http_version``/``headers``/``raw_content`` on messages,
``host``/``port``/``scheme`` on the request, ``client_conn.sockname`` for the
listener port and ``kill()`` on the flow.
"""

import json
from pathlib import Path

import pytest

from migt.errors import ErrorCollector
from migt.proxy.addon import MIGTAddon
from migt.proxy.adapter import (
    Decision,
    FlowEdit,
    apply_decision,
    apply_request_bytes,
    flow_to_exchange,
    listener_port,
    serialize_request,
)
from migt.proxy.sessions import (
    Capture,
    CaptureStore,
    SessionManager,
    batch_passives_from_session,
    debatch_passive,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "headless"
MSG_DEF = str(FIXTURES / "msg_def.json")
SUITE = str(FIXTURES / "tests" / "test_presence.json")


class FakeHeaders:
    """mitmproxy Headers duck-type: multi-value mapping with items()."""

    def __init__(self, pairs=()):
        self._pairs = list(pairs)

    def items(self):
        return list(self._pairs)

    def clear(self):
        self._pairs = []

    def __setitem__(self, key, value):
        self._pairs = [(k, v) for k, v in self._pairs if k.lower() != key.lower()]
        self._pairs.append((key, value))

    def get(self, key, default=None):
        for k, v in self._pairs:
            if k.lower() == key.lower():
                return v
        return default


class FakeRequest:
    def __init__(self, method, path, headers, content=b"", scheme="https"):
        self.method = method
        self.path = path
        self.http_version = "HTTP/1.1"
        self.headers = headers
        self.raw_content = content
        self.host = "relying-party.org"
        self.port = 8001
        self.scheme = scheme


class FakeResponse:
    def __init__(self, code, headers, content=b"", reason=""):
        self.http_version = "HTTP/1.1"
        self.status_code = code
        self.reason = reason
        self.headers = headers
        self.raw_content = content


class FakeClientConn:
    def __init__(self, port):
        self.sockname = ("127.0.0.1", port)


class FakeFlow:
    """mitmproxy HTTPFlow duck-type for the adapter surface."""

    def __init__(self, request, response=None, listen_port=8080):
        self.request = request
        self.response = response
        self.client_conn = FakeClientConn(listen_port)
        self.killed = False

    def kill(self):
        self.killed = True


def _ec_jwt_flow(listen_port=8080):
    """A completed /.well-known/openid-federation flow over the fake objects."""
    jwt = (FIXTURES / "openid-federation").read_text(encoding="utf-8").strip()
    req = FakeRequest(
        "GET", "/.well-known/openid-federation",
        FakeHeaders([("Host", "relying-party.org:8001"), ("Accept", "*/*")]),
    )
    resp = FakeResponse(
        200, FakeHeaders([("Content-Type", "application/entity-statement+jwt")]),
        jwt.encode(),
    )
    return FakeFlow(req, resp, listen_port=listen_port)


# --- adapter -----------------------------------------------------------------

def test_serialize_request_bytes():
    flow = _ec_jwt_flow()
    raw = serialize_request(flow.request)
    assert raw.startswith(b"GET /.well-known/openid-federation HTTP/1.1\r\n")
    assert b"Host: relying-party.org:8001\r\n" in raw
    assert raw.endswith(b"\r\n\r\n")


def test_flow_to_exchange_round_trip():
    flow = _ec_jwt_flow()
    exchange = flow_to_exchange(flow)
    assert exchange.request_url == "https://relying-party.org:8001/.well-known/openid-federation"
    assert exchange.status == 200
    assert exchange.headers_req[0] == "GET /.well-known/openid-federation HTTP/1.1"
    assert b"entity-statement+jwt" in exchange.response
    # response body carries the JWT through to the engine model
    from migt.messages.http_message import HttpExchange
    assert HttpExchange.from_raw(exchange.request, exchange.response).status == 200


def test_listener_port_from_sockname_and_override():
    flow = _ec_jwt_flow(listen_port=8081)
    assert listener_port(flow) == 8081
    flow.listen_port = 9090  # synthetic override wins
    assert listener_port(flow) == 9090


def test_apply_request_bytes_writes_back():
    flow = _ec_jwt_flow()
    edited = (
        b"POST /callback HTTP/1.1\r\nHost: rp.example.org\r\nX-Edit: yes\r\n"
        b"\r\npayload"
    )
    apply_request_bytes(flow.request, edited)
    assert flow.request.method == "POST"
    assert flow.request.path == "/callback"
    assert flow.request.headers.get("X-Edit") == "yes"
    assert flow.request.raw_content == b"payload"


def test_apply_decision_modify_only_when_different():
    flow = _ec_jwt_flow()
    edit = FlowEdit(request=b"GET /same HTTP/1.1\r\nHost: h\r\n\r\n")
    raw = serialize_request(flow.request)
    edit.request = raw  # identical -> no change
    assert apply_decision(flow, Decision.MODIFY, edit) is False

    edit.request = b"GET /other HTTP/1.1\r\nHost: h\r\n\r\n"
    assert apply_decision(flow, Decision.MODIFY, edit) is True
    assert flow.request.path == "/other"


def test_apply_decision_drop_kills_flow():
    flow = _ec_jwt_flow()
    assert apply_decision(flow, Decision.DROP) is False
    assert flow.killed is True


# --- session routing and capture store ---------------------------------------

def test_session_manager_port_per_session():
    manager = SessionManager()
    manager.register("rp", 8081)
    manager.register("sa", 8082)
    assert manager.resolve_port(8082) == "sa"
    assert manager.resolve_port(8080) == ""  # unscoped, never inferred from Host
    assert manager.resolve_port(None) == ""


def test_capture_store_scoping():
    store = CaptureStore()
    first = store.add(Capture(capture_id=0, session="rp"))
    second = store.add(Capture(capture_id=1, session=""))
    assert store.captures_for("rp") == [first]
    assert store.captures_for("") == [second]  # unscoped bucket separate
    assert store.exchanges_for("rp") == []  # no exchange yet


def test_passive_batching_java_parity():
    from migt.language.test_parser import TestModel

    a = TestModel(name="a", type="passive", sessions=["s1"], operations=[])
    b = TestModel(name="b", type="passive", sessions=["s1"], operations=[])
    c = TestModel(name="c", type="passive", sessions=["s2"], operations=[])
    batch = batch_passives_from_session([a, b, c])
    assert batch == {"s1": [a, b], "s2": [c]}
    assert debatch_passive(batch) == [a, b, c]
    with pytest.raises(ValueError):
        batch_passives_from_session(
            [TestModel(name="bad", type="passive", sessions=[], operations=[])]
        )


# --- addon -------------------------------------------------------------------

def _make_addon(session_ports='{"s1": 8081}'):
    addon = MIGTAddon()
    addon.apply_options(msg_def=[MSG_DEF], suites=[SUITE], session_ports=session_ports)
    return addon


def test_addon_options_load_suites_and_sessions():
    addon = _make_addon()
    assert not addon.setup_errors.errors
    assert addon.sessions.resolve_port(8081) == "s1"
    assert addon.passive_enabled is True


def test_addon_bad_session_ports_is_setup_error():
    addon = MIGTAddon()
    addon.apply_options(msg_def=[MSG_DEF], session_ports="{oops")
    assert any("migt_session_ports" in e.message for e in addon.setup_errors.errors)


def test_addon_request_then_response_runs_passives():
    addon = _make_addon()
    flow = _ec_jwt_flow(listen_port=8081)
    addon.request(flow)
    assert len(addon.store.all_captures()) == 1
    assert addon.store.all_captures()[0].session == "s1"

    outcomes = addon.response(flow)
    # test_presence.json passes against the captured exchange (engine parity)
    assert len(outcomes) == 1
    assert outcomes[0].passed is True, outcomes[0].result_string or outcomes[0].error
    assert outcomes[0].matched_total == 1
    # capture now holds the completed exchange
    stored = addon.store.all_captures()[0].exchange
    assert stored.status == 200


def test_addon_unscoped_flow_recorded_not_executed():
    addon = _make_addon()
    flow = _ec_jwt_flow(listen_port=8080)  # wrong port -> unscoped
    addon.request(flow)
    outcomes = addon.response(flow)
    assert outcomes == []  # never silently applied to an unscoped flow
    assert addon.store.captures_for("")[0].session == ""


def test_addon_wrong_port_dropped_from_session_flow():
    addon = _make_addon()
    addon.request(_ec_jwt_flow(listen_port=8081))  # scoped capture
    addon.request(_ec_jwt_flow(listen_port=8080))  # unscoped capture
    assert len(addon.store.exchanges_for("s1")) == 1
    assert len(addon.store.exchanges_for("")) == 1


def test_addon_request_only_capture_has_no_response_snapshot():
    addon = _make_addon()
    flow = FakeFlow(_ec_jwt_flow().request, None, listen_port=8080)
    addon.request(flow)
    capture = addon.store.all_captures()[0]
    assert capture.exchange.response is None
    assert capture.exchange.request is not None
