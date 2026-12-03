"""FastAPI application exposing the same service (deployment path).

Requires the ``api`` extra (``pip install -e "python[api]"`` — FastAPI and
uvicorn are not available in the offline build environment, so this module
imports them lazily and is exercised only by the contract tests that run
against the stdlib adapter, which shares the exact service semantics).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from migt.api.service import ApiError, ApiService


def create_app(testdata_dir: Path) -> Any:
    """Build the FastAPI app with the two Java-parity endpoints."""
    try:
        from fastapi import FastAPI, HTTPException, Request, Response
    except ImportError as exc:  # pragma: no cover - needs the api extra
        raise ImportError(
            "the FastAPI application requires the 'api' extra: "
            'pip install -e "python[api]"'
        ) from exc

    app = FastAPI(
        title="MIG-T API",
        version="1.0.0",
        description="Python replacement of the MIG-T Spring Boot demo API",
    )
    service = ApiService(testdata_dir)

    @app.get("/", response_class=None, include_in_schema=False)
    def index() -> Response:
        from fastapi.responses import HTMLResponse

        from migt.api.webui import get_index_html

        return HTMLResponse(get_index_html())

    @app.get("/api/tests/selectprotocol")
    def select_protocol() -> list[str]:
        return service.select_protocol()

    @app.get("/api/tests/suites")
    def suites(protocol: str = "") -> dict[str, Any]:
        try:
            return {"suites": service.list_suite_files(protocol)}
        except ApiError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message) from exc

    @app.get("/api/tests/suite")
    def suite(path: str) -> dict[str, Any]:
        try:
            return service.read_suite(path)
        except ApiError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message) from exc

    @app.post("/api/validate")
    async def validate(request: Request) -> dict[str, Any]:
        raw = (await request.body()).decode("utf-8")
        return service.validate_suite_json(raw)

    @app.post("/api/tests/run")
    async def run_suite_capture(request: Request) -> dict[str, Any]:
        try:
            payload = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"invalid JSON body: {exc}") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="request body must be a JSON object")
        try:
            return service.run_suite_capture(payload.get("path", ""), payload.get("capture"))
        except ApiError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message) from exc

    @app.post("/api/tests/openidfederationbrowser")
    async def openid_federation_browser(request: Request) -> dict[str, Any]:
        try:
            payload = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"invalid JSON body: {exc}") from exc
        try:
            return service.run_openid_federation_browser(payload)
        except ApiError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message) from exc

    return app
