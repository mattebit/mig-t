"""Active-test execution and interception coordination (Java parity)."""

import base64
import hashlib
import json
import threading

import pytest

from migt.domain.variables import Var
from migt.engine.active import (
    DEFAULT_ACTIVE_PORT,
    ActiveOutcome,
    execute_active_operation,
    execute_active_test,
)
from migt.language.message_types import MessageType
from migt.messages.http_message import HttpExchange
from migt.operations.at_hash import generate_at_hash
from migt.operations.decode import OperationAPI
from migt.proxy.addon import MIGTAddon
from migt.proxy.coordinator import ActiveCoordinator

from test_proxy_addon import FakeHeaders, FakeRequest, FakeResponse, FakeFlow


def _exchange(request, response=None):
    return HttpExchange.from_raw(
        request.encode() if isinstance(request, str) else request,
        response.encode() if isinstance(response, str) else response,
    )


def _api(message, is_request=True, vars=None):
    return OperationAPI(message, is_request, vars if vars is not None else [])


# --- at_hash -------------------------------------------------------------------

def test_generate_at_hash_vector():
    # manual reference: sha256 of the token, first 16 bytes, urlsafe base64
    token = "access-token-value"
    hashed = hashlib.sha256(token.encode()).digest()[:16]
    expected = base64.urlsafe_b64encode(hashed).decode().rstrip("=")
    assert generate_at_hash(token, "RS256") == expected


def test_generate_at_hash_unsupported_alg():
    from migt.errors import MIGTRuntimeError

    with pytest.raises(MIGTRuntimeError):
        generate_at_hash("tok", "none")  # alg[1:] = "one" -> unsupported (Java parity)


def _at_hash_response(op=None):
    token = "the-access-token"
    at_hash = generate_at_hash(token, "RS256")
    id_token = (
        base64.urlsafe_b64encode(json.dumps({"alg": "RS256"}).encode()).decode().rstrip("=")
        + "."
        + base64.urlsafe_b64encode(json.dumps({"at_hash": at_hash}).encode()).decode().rstrip("=")
        + ".c2ln"
    )
    body = json.dumps({"id_token": id_token, "access_token": token})
    return _exchange(
        "POST /token HTTP/1.1\r\nHost: h\r\n\r\n",
        "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nX-Pass: yes\r\n\r\n" + body,
    )


def test_at_hash_check_passes():
    from migt.operations.at_hash import AtHashCheck

    at = AtHashCheck()
    at.execute(_api(_at_hash_response(), is_request=False))
    assert at.applicable is True
    assert at.result is True


def test_at_hash_check_tampered_fails():
    from migt.operations.at_hash import AtHashCheck

    msg = _at_hash_response()
    doc = json.loads(msg.get_body_str(False))
    head_b64, payload_b64, sig = doc["id_token"].split(".")
    payload = json.loads(base64.urlsafe_b64decode(payload_b64 + "=="))
    payload["at_hash"] = "wrong"
    tampered = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    doc["id_token"] = f"{head_b64}.{tampered}.{sig}"
    msg.set_body(False, json.dumps(doc).encode())
    at = AtHashCheck()
    at.execute(_api(msg, is_request=False))
    assert at.result is False


def test_at_hash_check_rejects_request():
    from migt.errors import MIGTRuntimeError
    from migt.operations.at_hash import AtHashCheck

    with pytest.raises(MIGTRuntimeError):
        AtHashCheck().execute(_api(_exchange("GET / HTTP/1.1\r\nHost: h\r\n\r\n")))


# --- execute_active_operation -----------------------------------------------------

def test_active_op_requires_intercept_action():
    op = {"message type": "resp", "checks": []}
    outcome = execute_active_operation(op, _api(_at_hash_response(), is_request=False))
    assert outcome.applicable is False
    assert outcome.error == "invalid action in operation"


def test_active_op_preconditions_gate_execution():
    op = {
        "message type": "resp",
        "action": "intercept",
        "preconditions": [{"in": "head", "check param": "X-Pass", "is": "yes"}],
        "checks": [{"in": "body", "check": "id_token", "is present": "true"}],
    }
    api = _api(_at_hash_response(), is_request=False)
    outcome = execute_active_operation(op, api)
    assert outcome.applicable is True
    assert outcome.result is True

    # precondition check fails -> not applicable (Java assigns the result)
    bad = _at_hash_response()
    bad.remove_head_parameter(False, "X-Pass")
    outcome2 = execute_active_operation(op, _api(bad, is_request=False))
    assert outcome2.applicable is False


def test_active_op_replace_request_with_saved_message():
    saved = b"GET /replayed HTTP/1.1\r\nHost: h\r\n\r\n"
    op = {
        "message type": "req",
        "action": "intercept",
        "replace request": "saved_msg",
    }
    msg = _exchange("GET /orig HTTP/1.1\r\nHost: h\r\n\r\n")
    outcome = execute_active_operation(op, _api(msg, vars=[Var("saved_msg", saved)]))
    assert outcome.applicable is True
    assert outcome.edited_request == saved  # no modules: replacement stands


def test_active_op_replace_module_overwrites_replacement():
    saved = b"GET /replayed HTTP/1.1\r\nHost: h\r\n\r\n"
    op = {
        "message type": "req",
        "action": "intercept",
        "replace request": "saved_msg",
        "message operations": [{"from": "head", "add": "X-Edit", "in": "1"}],
    }
    msg = _exchange("GET /orig HTTP/1.1\r\nHost: h\r\n\r\n")
    outcome = execute_active_operation(op, _api(msg, vars=[Var("saved_msg", saved)]))
    # Java: a module's setAPI overwrites processed_message
    assert outcome.edited_request != saved
    assert b"X-Edit: 1" in outcome.edited_request


def test_active_op_missing_replace_variable_not_applicable():
    op = {"message type": "req", "action": "intercept", "replace request": "nope"}
    outcome = execute_active_operation(op, _api(_exchange("GET / HTTP/1.1\r\nHost: h\r\n\r\n")))
    assert outcome.applicable is False


def test_active_op_then_drop():
    op = {"message type": "req", "action": "intercept", "then": "drop"}
    outcome = execute_active_operation(op, _api(_exchange("GET / HTTP/1.1\r\nHost: h\r\n\r\n")))
    assert outcome.drop is True
    assert outcome.applicable is True


def test_active_op_message_ops_and_checks_and_save():
    op = {
        "message type": "req",
        "action": "intercept",
        "message operations": [{"from": "url", "save": "x", "as": "state"}],
        "checks": [],
        "save": "req_copy",
    }
    msg = _exchange("GET /a?x=1 HTTP/1.1\r\nHost: h\r\n\r\n")
    msg.request_url = "https://h/a?x=1"
    vars: list[Var] = []
    outcome = execute_active_operation(op, _api(msg, vars=vars))
    assert outcome.applicable is True
    assert vars[0].get_value_string() == "1"  # from the message operation save
    assert vars[1].name == "req_copy"  # operation save of the whole request


def test_active_op_edit_decision_modify():
    op = {
        "message type": "req",
        "action": "intercept",
        "message operations": [{"from": "head", "edit": "Host", "in": "edited.org"}],
    }
    msg = _exchange("GET / HTTP/1.1\r\nHost: h\r\n\r\n")
    outcome = execute_active_operation(op, _api(msg))
    assert b"edited.org" in outcome.edited_request


# --- coordinator ----------------------------------------------------------------

_MSG_TYPES = [
    MessageType(
        name="req", is_request=True,
        checks=[{"in": "url", "check": "/target", "is present": "true"}],
    ),
]

_ACTIVE_OP = {
    "message type": "req",
    "action": "intercept",
    "message operations": [{"from": "head", "edit": "Host", "in": "edited.org"}],
}


def _target_flow(listen_port=8080):
    req = FakeRequest("GET", "/target", FakeHeaders([("Host", "h"), ("Accept", "*/*")]))
    return FakeFlow(req, listen_port=listen_port)


def _wait_pending(coordinator, port, timeout=2.0):
    """Deterministically wait until the executor registered its pending op."""
    import time

    deadline = time.time() + timeout
    while port not in coordinator.pending_ports and time.time() < deadline:
        time.sleep(0.005)
    return port in coordinator.pending_ports


def test_coordinator_offer_fulfills_submit():
    coordinator = ActiveCoordinator(_MSG_TYPES)
    results: list[ActiveOutcome] = []

    def executor():
        results.append(coordinator.submit(8080, _ACTIVE_OP, []))

    thread = threading.Thread(target=executor)
    thread.start()
    assert _wait_pending(coordinator, 8080)
    flow = _target_flow()
    exchange = HttpExchange.from_raw(
        __import__("migt.proxy.adapter", fromlist=["serialize_request"]).serialize_request(flow.request),
        None,
    )
    outcome = coordinator.offer(exchange, is_request=True, port=8080)
    thread.join(timeout=5)
    assert outcome is not None
    assert outcome.applicable is True
    assert results[0].applicable is True
    assert coordinator.pending_ports == []


def test_coordinator_unmatched_message_passes():
    coordinator = ActiveCoordinator(_MSG_TYPES)
    holder: list = []

    def executor():
        holder.append(coordinator.submit(8080, _ACTIVE_OP, []))

    thread = threading.Thread(target=executor)
    thread.start()
    assert _wait_pending(coordinator, 8080)
    # non-matching message -> None (passes through), pending stays
    other = _exchange("GET /elsewhere HTTP/1.1\r\nHost: h\r\n\r\n")
    assert coordinator.offer(other, is_request=True, port=8080) is None
    assert coordinator.pending_ports == [8080]
    coordinator.offer(_exchange("GET /target HTTP/1.1\r\nHost: h\r\n\r\n"),
                      is_request=True, port=8080)
    thread.join(timeout=5)
    assert holder[0].applicable is True


def test_coordinator_timeout():
    coordinator = ActiveCoordinator(_MSG_TYPES, timeout=0.05)
    outcome = coordinator.submit(8080, _ACTIVE_OP, [])
    assert outcome.applicable is False
    assert "timeout" in outcome.error


def test_coordinator_apply_outcome_modify_and_drop():
    coordinator = ActiveCoordinator(_MSG_TYPES)
    flow = _target_flow()
    exchange = _exchange(
        "GET /target HTTP/1.1\r\nHost: h\r\n\r\n",
    )
    outcome = coordinator.offer(exchange, is_request=True, port=8080)  # no pending -> None
    assert outcome is None

    class FakePending:
        pass

    # direct apply path with a fabricated outcome
    from migt.engine.active import ActiveOutcome as AO

    out = AO(applicable=True, edited_request=b"GET /target HTTP/1.1\r\nHost: edited.org\r\n\r\n")
    assert coordinator.apply_outcome(flow, out) is True
    assert flow.request.headers.get("Host") == "edited.org"

    out2 = AO(applicable=True, drop=True)
    assert coordinator.apply_outcome(flow, out2) is False
    assert flow.killed is True


# --- addon integration ------------------------------------------------------------

def test_addon_request_hook_intercepts_and_edits():
    from pathlib import Path

    from test_proxy_addon import _ec_jwt_flow

    fixtures = Path(__file__).resolve().parent / "fixtures" / "headless"
    addon = MIGTAddon()
    addon.apply_options(
        msg_def=[str(fixtures / "msg_def.json")], session_ports='{"s1": 8081}',
    )
    coordinator = addon.enable_active(timeout=1.0)
    op = {
        "message type": "Entity Configuration request RP",
        "action": "intercept",
        "message operations": [{"from": "head", "edit": "Host", "in": "edited.org"}],
    }
    holder: list = []

    def executor():
        holder.append(coordinator.submit(8081, op, []))

    thread = threading.Thread(target=executor)
    thread.start()
    assert _wait_pending(coordinator, 8081)
    flow = _ec_jwt_flow(listen_port=8081)
    addon.request(flow)
    thread.join(timeout=5)
    assert holder[0].applicable is True
    # decision applied to the live flow
    assert flow.request.headers.get("Host") == "edited.org"


def test_addon_unscoped_flow_never_intercepted():
    from pathlib import Path

    fixtures = Path(__file__).resolve().parent / "fixtures" / "headless"
    addon = MIGTAddon()
    addon.apply_options(msg_def=[str(fixtures / "msg_def.json")], session_ports='{"s1": 8081}')
    coordinator = addon.enable_active(timeout=0.1)
    holder: list = []

    def executor():
        holder.append(coordinator.submit(8081, _ACTIVE_OP, []))

    thread = threading.Thread(target=executor)
    thread.start()
    assert _wait_pending(coordinator, 8081)
    addon.request(_target_flow(listen_port=8080))  # wrong port -> unscoped
    thread.join(timeout=5)
    assert holder[0].applicable is False
    assert "timeout" in holder[0].error


# --- execute_active_test -------------------------------------------------------------

def test_execute_active_test_runs_operations_in_order():
    import time

    coordinator = ActiveCoordinator(_MSG_TYPES)
    test = type("T", (), {
        "name": "active", "description": "d",
        "operations": [
            {"message type": "req", "action": "intercept", "checks": []},
            {"message type": "req", "action": "intercept", "checks": []},
        ],
    })()

    holder: list = []

    def executor():
        holder.append(execute_active_test(test, _MSG_TYPES, coordinator, {"s1": 8080}))

    thread = threading.Thread(target=executor)
    thread.start()
    # Offers race with the executor's re-submission between operations, so
    # keep offering until the test completes (misses are harmless no-ops).
    exchange = _exchange("GET /target HTTP/1.1\r\nHost: h\r\n\r\n")
    deadline = time.time() + 5
    while thread.is_alive() and time.time() < deadline:
        coordinator.offer(exchange, is_request=True, port=8080)
        time.sleep(0.01)
    thread.join(timeout=5)
    assert holder and holder[0].passed is True
    assert holder[0].applicable is True


def test_execute_active_test_failing_operation_stops():
    coordinator = ActiveCoordinator(_MSG_TYPES)
    fail_op = {
        "message type": "req", "action": "intercept",
        "checks": [{"in": "head", "check param": "Host", "is": "never"}],
    }
    test = type("T", (), {
        "name": "active", "description": "d",
        "operations": [fail_op],
    })()
    holder: list = []

    def executor():
        holder.append(execute_active_test(test, _MSG_TYPES, coordinator, {}))

    thread = threading.Thread(target=executor)
    thread.start()
    assert _wait_pending(coordinator, DEFAULT_ACTIVE_PORT)
    coordinator.offer(_exchange("GET /target HTTP/1.1\r\nHost: h\r\n\r\n"),
                      is_request=True, port=DEFAULT_ACTIVE_PORT)
    thread.join(timeout=5)
    assert holder[0].passed is False
    assert holder[0].applicable is True


def test_execute_active_test_start_without_driver_errors():
    coordinator = ActiveCoordinator(_MSG_TYPES)
    test = type("T", (), {
        "name": "active", "description": "d", "sessions": ["s1"],
        "operations": [{"session": "s1", "action": "start"}],
    })()
    outcome = execute_active_test(test, _MSG_TYPES, coordinator, {"s1": 8080})
    assert outcome.passed is False
    assert outcome.applicable is False
    assert "driver" in outcome.error


def test_execute_active_test_undefined_session_not_applicable():
    coordinator = ActiveCoordinator(_MSG_TYPES)
    test = type("T", (), {
        "name": "active", "description": "d",
        "operations": [{
            "message type": "req", "action": "intercept",
            "from session": "ghost", "checks": [],
        }],
    })()
    outcome = execute_active_test(test, _MSG_TYPES, coordinator, {"s1": 8080})
    assert outcome.passed is False
    assert outcome.applicable is False
