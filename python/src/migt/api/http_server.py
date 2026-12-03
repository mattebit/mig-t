"""Standard-library HTTP adapter for :class:`migt.api.service.ApiService`.

Development/testing server so the API works with zero dependencies (the
offline environment has no FastAPI/uvicorn). The FastAPI application in
``fastapi_app.py`` exposes the identical service for deployment. Also serves
the web UI (``webui.py``) at ``GET /`` — plan §10, not a Java-parity route.
"""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from migt.api.service import ApiError, ApiService


class _Handler(BaseHTTPRequestHandler):
    service: ApiService = None  # type: ignore[assignment]

    def _send_json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> bytes:
        length = int(self.headers.get("Content-Length", 0) or 0)
        return self.rfile.read(length) if length else b""

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        split = urlsplit(self.path)
        path, query = split.path, parse_qs(split.query)
        if path in ("/", "/index.html", "/ui"):
            from migt.api.webui import get_index_html

            body = get_index_html().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        try:
            if path == "/api/tests/selectprotocol":
                self._send_json(200, self.service.select_protocol())
            elif path == "/api/tests/suites":
                self._send_json(200, {
                    "suites": self.service.list_suite_files(
                        query.get("protocol", [""])[0]
                    )
                })
            elif path == "/api/tests/suite":
                self._send_json(200, self.service.read_suite(
                    query.get("path", [""])[0]
                ))
            else:
                self._send_json(404, {"error": "not found"})
        except ApiError as exc:
            self._send_json(exc.status, {"error": exc.message})
        except Exception as exc:  # noqa: BLE001 - handler boundary
            self._send_json(500, {"error": str(exc)})

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path not in ("/api/tests/openidfederationbrowser", "/api/validate", "/api/tests/run"):
            self._send_json(404, {"error": "not found"})
            return
        raw = self._read_json_body()
        try:
            payload = json.loads(raw) if raw else {}
        except json.JSONDecodeError as exc:
            self._send_json(400, {"error": f"invalid JSON body: {exc}"})
            return
        try:
            if path == "/api/tests/openidfederationbrowser":
                self._send_json(200, self.service.run_openid_federation_browser(payload))
            elif path == "/api/validate":
                # body IS the suite JSON (validated as text)
                self._send_json(200, self.service.validate_suite_json(raw.decode("utf-8")))
            else:
                if not isinstance(payload, dict):
                    self._send_json(422, {"error": "request body must be a JSON object"})
                    return
                self._send_json(200, self.service.run_suite_capture(
                    payload.get("path", ""), payload.get("capture"),
                ))
        except ApiError as exc:
            self._send_json(exc.status, {"error": exc.message})
        except Exception as exc:  # noqa: BLE001 - handler boundary
            self._send_json(500, {"error": str(exc)})

    def log_message(self, format: str, *args: Any) -> None:  # keep tests quiet
        pass


def create_server(service: ApiService, host: str = "127.0.0.1", port: int = 0):
    """Build a ready-to-serve ``ThreadingHTTPServer`` (port 0 = ephemeral)."""
    handler = type("BoundHandler", (_Handler,), {"service": service})
    return ThreadingHTTPServer((host, port), handler)


def serve(testdata_dir: Path, host: str = "127.0.0.1", port: int = 8000) -> None:
    """Blocking dev server (``python -m migt.api``)."""
    server = create_server(ApiService(testdata_dir), host, port)
    actual_port = server.server_address[1]
    print(f"migt API listening on http://{host}:{actual_port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()
