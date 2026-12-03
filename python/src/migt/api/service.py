"""HTTP API layer replacing the Spring Boot demo (``api/demo``).

``service.py`` holds the endpoint semantics, framework-free: the same
service object backs the stdlib dev server (``http_server.py``, used for the
offline test-suite) and the FastAPI application (``fastapi_app.py``, the
deployment path once the ``api`` extra is installed).

Ports of ``TestController`` + ``TestService``:

- ``GET /api/tests/selectprotocol`` → directory names under
  ``testdata/tests`` (Java lists the folder names directly);
- ``POST /api/tests/openidfederationbrowser`` → builds one synthetic
  ``/.well-known/openid-federation`` exchange from the browser capture
  (Java ``HTTPReqRes(url, host, 443, "https", null, body, ...)``), runs every
  passive test under ``testdata/tests/{protocol}/{entity}/{type}/`` with the
  Java placeholder substitutions and returns the ``TestResultResponse``
  shape ``{"result": summary, "tests": [...]}``.

Java behaviors preserved: the if-else placeholder chain (only the FIRST of
``{Receiver}``/``{entity_id}``/``{subordinate_entity_id}``/``{now()}`` is
substituted per test), the capture URL truncated at ``/.well-known``, the
mode filter falling back to all files when no filename matches, active tests
skipped, and per-test error rows ("ERRORE: ..."). Deviations: header-map
iteration order is deterministic (Java's HashMap is not), and validation
errors are 4xx JSON instead of Spring's 500 from an NPE.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from migt.engine.passive import run_suite
from migt.errors import ErrorCollector, MIGTParseError
from migt.language.message_types import parse_message_types
from migt.language.test_parser import TestModel, parse_test_suite
from migt.messages.http_message import HttpExchange

_CAPTURE_FIELDS = (
    "url", "method", "status", "protocol", "type", "entityFederationType", "body",
)

_PLACEHOLDERS = ("{Receiver}", "{entity_id}", "{subordinate_entity_id}", "{now()}")


class ApiError(Exception):
    """Endpoint error carrying an HTTP status (maps to a JSON error body)."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass
class Capture:
    """Validated ``HttpCaptureOIFBrowser``."""

    url: str
    method: str
    request_headers: dict[str, str]
    status: int
    status_text: str
    response_headers: dict[str, str]
    protocol: str
    type: str
    entity_federation_type: str
    body: str

    @classmethod
    def from_dict(cls, data: Any) -> "Capture":
        if not isinstance(data, dict):
            raise ApiError(422, "request body must be a JSON object")
        missing = [f for f in _CAPTURE_FIELDS if data.get(f) in (None, "")]
        if missing:
            raise ApiError(422, f"missing required field(s): {', '.join(missing)}")
        status = data["status"]
        try:
            status = int(status)
        except (TypeError, ValueError):
            raise ApiError(422, '"status" must be an integer') from None
        headers_ok = isinstance(data.get("requestHeaders", {}), dict) and isinstance(
            data.get("responseHeaders", {}), dict
        )
        if not headers_ok:
            raise ApiError(422, '"requestHeaders"/"responseHeaders" must be objects')
        return cls(
            url=str(data["url"]),
            method=str(data["method"]),
            request_headers={
                str(k): str(v) for k, v in data.get("requestHeaders", {}).items()
            },
            status=status,
            status_text=str(data.get("statusText", "OK")),
            response_headers={
                str(k): str(v) for k, v in data.get("responseHeaders", {}).items()
            },
            protocol=str(data["protocol"]),
            type=str(data["type"]),
            entity_federation_type=str(data["entityFederationType"]),
            body=str(data["body"]),
        )


class ApiService:
    """Framework-free port of the Spring ``TestController``/``TestService``."""

    def __init__(self, testdata_dir: Path):
        self.testdata_dir = Path(testdata_dir)
        self.tests_dir = self.testdata_dir / "tests"
        self._msg_types: list[Any] | None = None
        self._msg_def_errors: list[str] = []

    # --- GET /api/tests/selectprotocol ---------------------------------------

    def select_protocol(self) -> list[str]:
        """Java ``getTestFolderNames``: immediate subdirectory names."""
        if not self.tests_dir.is_dir():
            return []
        try:
            return sorted(
                p.name for p in self.tests_dir.iterdir() if p.is_dir()
            )
        except OSError:
            return []

    # --- POST /api/tests/openidfederationbrowser ------------------------------

    def _message_types(self) -> list[Any]:
        if self._msg_types is None:
            errors = ErrorCollector()
            msg_def = self.testdata_dir / "msg_def.json"
            if not msg_def.is_file():
                raise ApiError(500, f"msg_def.json not found in {self.testdata_dir}")
            self._msg_types = parse_message_types(
                msg_def.read_text(encoding="utf-8"), errors, source=str(msg_def),
            )
            self._msg_def_errors = errors.format_all().splitlines() if not errors.ok else []
        return self._msg_types

    def build_exchange(self, capture: Capture) -> HttpExchange:
        """Java ``HTTPReqRes(url, host, 443, "https", null, body, ...)`` port:
        synthetic GET request from the header map, response body = the JWT."""
        parts = urlsplit(capture.url)
        path = parts.path or "/"
        query = parts.query
        request_line = f"GET {path}{'?' + query if query else ''} HTTP/1.1"

        req_header_lines = [f"{k}: {v}" for k, v in capture.request_headers.items()]
        request = "\r\n".join([request_line] + req_header_lines) + "\r\n\r\n"

        status_line = f"HTTP/1.1 {capture.status} {capture.status_text or ''}"
        resp_header_lines = [f"{k}: {v}" for k, v in capture.response_headers.items()]
        response = "\r\n".join([status_line] + resp_header_lines) + "\r\n\r\n" + capture.body

        return HttpExchange.from_raw(
            request=request.encode("utf-8"),
            response=response.encode("utf-8"),
            host=parts.hostname or "",
            port=443,
            protocol="https",
            request_url=capture.url,
        )

    @staticmethod
    def _placeholder_value(capture: Capture) -> str:
        """Java: capture URL truncated before ``/.well-known``."""
        url = capture.url
        index = url.find("/.well-known")
        if index != -1:
            url = url[:index]
        return url

    @staticmethod
    def _substitute(test_json: dict[str, Any], value: str) -> dict[str, Any]:
        """Java's if-else chain: only the FIRST matching placeholder is
        replaced (all of its occurrences)."""
        raw = json.dumps(test_json)
        if "{Receiver}" in raw:
            raw = raw.replace("{Receiver}", value)
        elif "{entity_id}" in raw:
            raw = raw.replace("{entity_id}", value)
        elif "{subordinate_entity_id}" in raw:
            raw = raw.replace("{subordinate_entity_id}", value)
        elif "{now()}" in raw:
            raw = raw.replace("{now()}", str(int(time.time())))
        return json.loads(raw)

    def _test_files(self, modalita: str, sub_path: str) -> list[Path]:
        """Java ``listTestFiles``: sorted *.json under the sub path; the mode
        filter matches the filename without .json, falling back to all."""
        directory = self.tests_dir / sub_path
        if not directory.is_dir():
            return []
        files = sorted(
            (p for p in directory.iterdir() if p.is_file() and p.suffix == ".json"),
            key=lambda p: p.name,
        )
        if not modalita or not modalita.strip():
            return files
        filtered = [
            p for p in files if p.stem.lower() == modalita.strip().lower()
        ]
        return filtered if filtered else files

    def run_openid_federation_browser(
        self, capture_data: Any, modalita: str = "jwt",
    ) -> dict[str, Any]:
        capture = Capture.from_dict(capture_data)
        msg_types = self._message_types()
        exchange = self.build_exchange(capture)
        placeholder = self._placeholder_value(capture)

        sub_path = f"{capture.protocol}/{capture.entity_federation_type}/{capture.type}"
        try:
            test_files = self._test_files(modalita, sub_path)
        except OSError as exc:
            raise ApiError(500, f"Errore di lettura dei file di test: {exc}") from exc

        test_jsons: list[dict[str, Any]] = []
        for test_file in test_files:
            test_jsons.extend(self._suite_tests(test_file))
        return self._run_test_jsons(test_jsons, msg_types, exchange, placeholder)

    def _run_test_jsons(
        self,
        test_jsons: list[dict[str, Any]],
        msg_types: list[Any],
        exchange: HttpExchange,
        placeholder: str,
    ) -> dict[str, Any]:
        """Shared passive runner: returns the Java ``TestResultResponse`` shape."""
        outcomes: list[dict[str, Any]] = []
        passed_count = 0
        total_count = 0

        for test_json in test_jsons:
            if str(test_json.get("type", "")).lower() == "active":
                continue  # Java: active tests skipped on this endpoint
            position = test_json.get("position", "")
            name = test_json.get("name", "")
            try:
                resolved = self._substitute(test_json, placeholder)
                suite = self._wrap_single_test(resolved)
                suite_outcomes = run_suite(suite, msg_types, [exchange])
                for outcome in suite_outcomes:
                    note = (
                        " (nessun messaggio abbinato)"
                        if outcome.matched_total == 0 else ""
                    )
                    message = (
                        f"ERRORE: {outcome.error}" if outcome.passed is None
                        else ("PASSED" if outcome.passed else "FAILED") + note
                    )
                    outcomes.append({
                        "testName": outcome.name,
                        "description": outcome.description,
                        "applicable": outcome.passed is not None,
                        "type": "passive",
                        "message": message,
                        "positionJWT": position,
                    })
                    if outcome.passed is not None:
                        total_count += 1
                        if outcome.passed:
                            passed_count += 1
            except Exception as exc:  # noqa: BLE001 - Java catches Throwable
                outcomes.append({
                    "testName": name,
                    "description": None,
                    "applicable": False,
                    "type": "passive",
                    "message": f"ERRORE: {exc}",
                    "positionJWT": position,
                })

        summary = (
            "Nessun test eseguito" if total_count == 0
            else f"{passed_count}/{total_count} test passati"
        )
        return {"result": summary, "tests": outcomes}

    # --- web-UI endpoints (plan §10, not part of the Java demo) ---------------

    def _resolve_tests_path(self, rel_path: str) -> Path:
        """Resolve a suite path relative to ``tests/``, refusing traversal."""
        if not rel_path or rel_path.startswith(("/", "\\")) or ".." in Path(rel_path).parts:
            raise ApiError(400, f"invalid suite path: {rel_path!r}")
        candidate = (self.tests_dir / rel_path).resolve()
        root = self.tests_dir.resolve()
        if root not in candidate.parents and candidate != root:
            raise ApiError(400, f"suite path outside tests directory: {rel_path!r}")
        return candidate

    def list_suite_files(self, sub_path: str = "") -> list[dict[str, str]]:
        """All suite files under ``tests/<sub_path>`` (recursive), for the UI."""
        root = self.tests_dir.resolve()
        directory = self._resolve_tests_path(sub_path) if sub_path else root
        if not directory.is_dir():
            raise ApiError(404, f"suite directory not found: {sub_path!r}")
        try:
            files = sorted(
                (p for p in directory.rglob("*.json") if p.is_file()),
                key=lambda p: str(p.relative_to(root)),
            )
        except OSError as exc:
            raise ApiError(500, f"Errore di lettura dei file di test: {exc}") from exc
        return [
            {
                "path": p.relative_to(root).as_posix(),
                "name": p.name,
                "dir": p.parent.relative_to(root).as_posix(),
            }
            for p in files
        ]

    def read_suite(self, rel_path: str) -> dict[str, Any]:
        """Return a suite document by path (relative to ``tests/``)."""
        path = self._resolve_tests_path(rel_path)
        if not path.is_file():
            raise ApiError(404, f"suite file not found: {rel_path!r}")
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise ApiError(500, f"cannot read suite {rel_path!r}: {exc}") from exc
        return doc

    def validate_suite_json(self, raw: str) -> dict[str, Any]:
        """Strict validation of pasted suite JSON (improvement over Java:
        the demo API never exposed the parser's diagnostics)."""
        errors = ErrorCollector()
        parse_test_suite(raw, errors, source="pasted suite")
        return {
            "ok": errors.ok,
            "errors": [
                {"message": e.message, "path": e.path, "source": e.source}
                for e in errors.errors
            ],
        }

    def run_suite_capture(self, rel_path: str, capture_data: Any) -> dict[str, Any]:
        """Run one suite file's passive tests against a browser capture."""
        capture = Capture.from_dict(capture_data)
        msg_types = self._message_types()
        exchange = self.build_exchange(capture)
        placeholder = self._placeholder_value(capture)
        doc = self.read_suite(rel_path)
        test_jsons = [
            t.get("test", {}) if isinstance(t, dict) else {}
            for t in doc.get("tests", []) if isinstance(t, dict)
        ]
        return self._run_test_jsons(test_jsons, msg_types, exchange, placeholder)

    def _suite_tests(self, test_file: Path) -> list[dict[str, Any]]:
        """Read a test-suite file; parse errors surface per test (Java: the
        suite JSON is read, then tests are iterated directly)."""
        try:
            raw = test_file.read_text(encoding="utf-8")
        except OSError as exc:
            raise ApiError(500, f"Errore di lettura dei file di test: {exc}") from exc
        try:
            doc = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ApiError(500, f"invalid test-suite JSON in {test_file.name}: {exc}") from exc
        tests = doc.get("tests", []) if isinstance(doc, dict) else []
        return [
            t.get("test", {}) if isinstance(t, dict) else {}
            for t in tests if isinstance(t, dict)
        ]

    @staticmethod
    def _wrap_single_test(test_json: dict[str, Any]) -> Any:
        """Parse a bare ``test`` object through the suite parser (Java builds
        ``new Test(testJson, messageTypes)`` directly)."""
        wrapper = {
            "test suite": {"name": "api", "description": "", "filter messages": True},
            "tests": [{"test": test_json}],
        }
        errors = ErrorCollector()
        suite = parse_test_suite(json.dumps(wrapper), errors, source="api")
        if not errors.ok:
            # Java: Test ctor ParsingException -> ERRORE row per test
            first = errors.errors[0] if errors.errors else None
            message = first.message if isinstance(first, MIGTParseError) else "parse error"
            raise ValueError(f"invalid test definition: {message}")
        return suite
