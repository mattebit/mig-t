"""API service + stdlib HTTP adapter tests (Spring demo parity).

The end-to-end tests run a real ThreadingHTTPServer on an ephemeral localhost
port and talk to it with urllib — no web framework required.
"""

import base64
import json
import threading
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from migt.api.http_server import create_server
from migt.api.service import ApiError, ApiService, Capture

REPO = Path(__file__).resolve().parents[2]
TESTDATA = REPO / "testdata"
JWT = (REPO / "testdata" / "headless" / "openid-federation").read_text(encoding="utf-8").strip()

CAPTURE = {
    "url": "https://relying-party.org:8001/.well-known/openid-federation",
    "method": "GET",
    "requestHeaders": {"Accept": "application/json", "Host": "relying-party.org:8001"},
    "status": 200,
    "statusText": "OK",
    "responseHeaders": {"Content-Type": "application/entity-statement+jwt"},
    "protocol": "OIDC_FEDERATION_1.1",
    "type": "EC",
    "entityFederationType": "Intermediate",
    "body": JWT,
}


@pytest.fixture(scope="module")
def service():
    return ApiService(TESTDATA)


@pytest.fixture(scope="module")
def server_url(service):
    server = create_server(service, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def _get(url):
    with urlopen(url, timeout=5) as response:
        return response.status, json.loads(response.read())


def _post(url, payload):
    request = Request(url, data=json.dumps(payload).encode(), method="POST",
                      headers={"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=30) as response:
            return response.status, json.loads(response.read())
    except HTTPError as exc:
        return exc.code, json.loads(exc.read())


# --- Capture validation ---------------------------------------------------------

def test_capture_missing_fields():
    with pytest.raises(ApiError) as exc:
        Capture.from_dict({"url": "https://x"})
    assert "missing required field" in exc.value.message
    assert exc.value.status == 422


def test_capture_status_must_be_int():
    bad = dict(CAPTURE, status="two hundred")
    with pytest.raises(ApiError):
        Capture.from_dict(bad)


# --- service semantics ------------------------------------------------------------

def test_select_protocol_lists_directories(service):
    protocols = service.select_protocol()
    assert protocols == sorted(protocols)
    assert "OIDC_FEDERATION_1.1" in protocols
    assert "OIDC_FEDERATION_ITALIAN_PROFILE" in protocols


def test_build_exchange_synthetic_message(service):
    capture = Capture.from_dict(CAPTURE)
    exchange = service.build_exchange(capture)
    assert exchange.headers_req[0] == "GET /.well-known/openid-federation HTTP/1.1"
    assert "Host: relying-party.org:8001" in exchange.headers_req
    assert exchange.status == 200
    assert exchange.request_url == capture.url
    assert exchange.get_body_str(False).startswith("eyJ")  # the JWT body


def test_run_endpoint_returns_java_shape(service):
    result = service.run_openid_federation_browser(CAPTURE)
    assert set(result) == {"result", "tests"}
    assert len(result["tests"]) > 0
    for outcome in result["tests"]:
        assert set(outcome) == {
            "testName", "description", "applicable", "type", "message", "positionJWT",
        }
        assert outcome["type"] == "passive"


def test_run_endpoint_summary_counts(service):
    result = service.run_openid_federation_browser(CAPTURE)
    outcomes = result["tests"]
    executed = [o for o in outcomes if not o["message"].startswith("ERRORE")]
    total = len(executed)
    passed = sum(1 for o in executed if o["message"].startswith("PASSED"))
    if total == 0:
        assert result["result"] == "Nessun test eseguito"
    else:
        assert result["result"] == f"{passed}/{total} test passati"


def test_placeholder_substitution(service):
    # {entity_id} tests receive the URL truncated before /.well-known
    placeholder = ApiService._placeholder_value(Capture.from_dict(CAPTURE))
    assert placeholder == "https://relying-party.org:8001"
    raw = json.dumps({"check": "{entity_id}", "other": "{now()}"})
    # Java chain: only the FIRST matching placeholder is substituted
    resolved = ApiService._substitute(json.loads(raw), placeholder)
    assert resolved == {"check": placeholder, "other": "{now()}"}


def test_now_placeholder_substitution(service):
    resolved = ApiService._substitute({"check": "{now()}"}, "x")
    assert isinstance(resolved["check"], str)
    assert abs(int(resolved["check"]) - time.time()) < 60


def test_mode_filter(service):
    all_outcomes = service.run_openid_federation_browser(CAPTURE, modalita="jwt")
    everything = service.run_openid_federation_browser(CAPTURE, modalita="does-not-exist")
    # Java: no filename match -> fall back to all files
    assert len(all_outcomes["tests"]) == len(everything["tests"])


def test_missing_protocol_folder_runs_nothing(service):
    result = service.run_openid_federation_browser(dict(CAPTURE, protocol="NOPE"))
    assert result["result"] == "Nessun test eseguito"
    assert result["tests"] == []


# --- end-to-end over real HTTP -------------------------------------------------------

def test_http_select_protocol(server_url):
    status, body = _get(server_url + "/api/tests/selectprotocol")
    assert status == 200
    assert "OIDC_FEDERATION_1.1" in body


def test_http_openidfederationbrowser(server_url):
    status, body = _post(server_url + "/api/tests/openidfederationbrowser", CAPTURE)
    assert status == 200
    assert "result" in body and "tests" in body
    assert len(body["tests"]) > 0


def test_http_validation_error(server_url):
    status, body = _post(server_url + "/api/tests/openidfederationbrowser", {"url": ""})
    assert status == 422
    assert "missing required field" in body["error"]


def test_http_invalid_json(server_url):
    request = Request(server_url + "/api/tests/openidfederationbrowser",
                      data=b"{nope", method="POST")
    try:
        with urlopen(request, timeout=5) as response:
            status, body = response.status, json.loads(response.read())
    except HTTPError as exc:
        status, body = exc.code, json.loads(exc.read())
    assert status == 400


def test_http_not_found(server_url):
    try:
        _get(server_url + "/api/unknown")
        assert False, "expected 404"
    except HTTPError as exc:
        assert exc.code == 404


def test_fastapi_app_needs_extra():
    """FastAPI is not installed offline: the wrapper must fail loudly, not
    silently import a fallback."""
    try:
        import fastapi  # noqa: F401

        pytest.skip("fastapi installed; wrapper importable")
    except ImportError:
        from migt.api.fastapi_app import create_app

        with pytest.raises(ImportError, match="api.*extra|extra.*api"):
            create_app(TESTDATA)
