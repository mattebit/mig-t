"""Phase 10 web UI: endpoints backing the UI, UI page, and path safety."""

import json
import threading
from pathlib import Path

import pytest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from migt.api.http_server import create_server
from migt.api.service import ApiError, ApiService
from migt.api.webui import get_index_html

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
    try:
        with urlopen(url, timeout=5) as response:
            return response.status, response.read()
    except HTTPError as exc:
        return exc.code, exc.read()


def _get_json(url):
    status, body = _get(url)
    return status, json.loads(body)


def _q(**params) -> str:
    from urllib.parse import urlencode

    return urlencode(params)


def _post_json(url, payload):
    request = Request(url, data=json.dumps(payload).encode(), method="POST",
                      headers={"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=30) as response:
            return response.status, json.loads(response.read())
    except HTTPError as exc:
        return exc.code, json.loads(exc.read())


# --- service layer ----------------------------------------------------------------

def test_list_suite_files_recursive(service):
    suites = service.list_suite_files("OIDC_FEDERATION_1.1")
    assert suites, "expected suite files"
    paths = {s["path"] for s in suites}
    assert all("/" in p or "\\" in p for p in paths), "paths are relative to tests/"
    assert all(not Path(p).is_absolute() for p in paths)


def test_list_suite_files_unknown_protocol(service):
    with pytest.raises(ApiError) as exc:
        service.list_suite_files("NOPE_9.9")
    assert exc.value.status == 404


def test_list_suite_files_relative_testdata_dir(tmp_path, monkeypatch):
    """Regression: testdata_dir given as a relative path must still resolve."""
    monkeypatch.chdir(REPO)
    relative_service = ApiService(TESTDATA.relative_to(REPO))
    suites = relative_service.list_suite_files("OIDC_FEDERATION_1.1")
    assert suites
    assert not Path(suites[0]["path"]).is_absolute()


def test_resolve_tests_path_rejects_traversal(service):
    with pytest.raises(ApiError) as exc:
        service._resolve_tests_path("../msg_def.json")
    assert exc.value.status == 400
    with pytest.raises(ApiError) as exc:
        service._resolve_tests_path("/etc/passwd")
    assert exc.value.status == 400


def test_read_suite_roundtrip(service):
    suites = service.list_suite_files("OIDC_FEDERATION_1.1")
    doc = service.read_suite(suites[0]["path"])
    assert "tests" in doc or "test suite" in doc


def test_validate_suite_json(service):
    ok = service.validate_suite_json(json.dumps({
        "test suite": {"name": "s", "description": "d", "filter messages": True},
        "tests": [{"test": {
            "name": "t", "description": "d", "position": "p",
            "type": "passive", "sessions": ["s1"],
            "operations": [{"message type": "entity configuration"}],
        }}],
    }))
    assert ok["ok"] is True and ok["errors"] == []


def test_validate_suite_json_reports_all_errors(service):
    result = service.validate_suite_json(json.dumps({
        "test suite": {"name": "s", "description": "d", "filter messages": True},
        "tests": [{"test": {
            "name": "t", "description": "d", "position": "p",
            "type": "passive", "sessions": ["s1"],
            "operations": [{}],
        }}],
    }))
    assert result["ok"] is False
    assert result["errors"]


def test_run_suite_capture(service):
    suites = service.list_suite_files("OIDC_FEDERATION_1.1")
    jwt_suites = [s for s in suites if "body.payload" in s["name"] and "presence" in s["name"]]
    path = (jwt_suites or suites)[0]["path"]
    result = service.run_suite_capture(path, CAPTURE)
    assert set(result) == {"result", "tests"}
    assert all(set(t) == {"testName", "description", "applicable", "type", "message", "positionJWT"}
               for t in result["tests"])


def test_run_suite_capture_missing_capture_field(service):
    suites = service.list_suite_files("OIDC_FEDERATION_1.1")
    bad = dict(CAPTURE)
    bad.pop("body")
    with pytest.raises(ApiError) as exc:
        service.run_suite_capture(suites[0]["path"], bad)
    assert exc.value.status == 422


# --- HTTP layer ---------------------------------------------------------------------

def test_http_serves_ui(server_url):
    status, body = _get(server_url + "/")
    assert status == 200
    html = body.decode("utf-8")
    assert "<title>MIG-T</title>" in html
    assert "/api/tests/selectprotocol" in html  # the page consumes the API
    # ui page matches the module export
    assert html == get_index_html()


def test_http_suites_endpoint(server_url):
    status, data = _get_json(server_url + "/api/tests/suites?protocol=OIDC_FEDERATION_1.1")
    assert status == 200
    assert data["suites"]


def test_http_suites_unknown(server_url):
    status, data = _get_json(server_url + "/api/tests/suites?protocol=NOPE")
    assert status == 404
    assert "error" in data


def test_http_suite_endpoint(server_url):
    _, suites_data = _get_json(server_url + "/api/tests/suites?protocol=OIDC_FEDERATION_1.1")
    path = suites_data["suites"][0]["path"]
    status, doc = _get_json(server_url + "/api/tests/suite?" + _q(path=path))
    assert status == 200
    assert isinstance(doc, dict)


def test_http_suite_traversal_rejected(server_url):
    status, data = _get_json(server_url + "/api/tests/suite?" + _q(path="../msg_def.json"))
    assert status == 400


def test_http_validate_endpoint(server_url):
    valid = json.dumps({
        "test suite": {"name": "s", "description": "d", "filter messages": True},
        "tests": [],
    })
    status, data = _post_json(server_url + "/api/validate", json.loads(valid))
    assert status == 200 and data["ok"] is True

    status, data = _post_json(server_url + "/api/validate", {"unexpected": True})
    assert status == 200 and data["ok"] is False
    assert data["errors"]


def test_http_run_endpoint(server_url):
    _, suites_data = _get_json(server_url + "/api/tests/suites?protocol=OIDC_FEDERATION_1.1")
    suites = suites_data["suites"]
    jwt_suites = [s for s in suites if "body.payload" in s["name"]]
    path = (jwt_suites or suites)[0]["path"]
    status, data = _post_json(server_url + "/api/tests/run", {"path": path, "capture": CAPTURE})
    assert status == 200
    assert "result" in data and "tests" in data


def test_http_run_missing_path(server_url):
    status, data = _post_json(server_url + "/api/tests/run",
                              {"path": "does/not/exist.json", "capture": CAPTURE})
    assert status == 404
    assert "error" in data


def test_http_legacy_routes_still_work(server_url):
    status, protocols = _get_json(server_url + "/api/tests/selectprotocol")
    assert status == 200 and isinstance(protocols, list)
    status, data = _post_json(server_url + "/api/tests/openidfederationbrowser", CAPTURE)
    assert status == 200 and "result" in data
