"""Register the catalog and release form separately to preserve console route order."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from src.console_error import ConsoleError
from src.operations_console_v1 import OperationsConsole
from src.publication import publish_readiness_ui_v1
from src.request_diagnostics_v1 import diagnostic_phase


def install_active_publications_route(
    app: FastAPI, state: OperationsConsole, *, require: Callable[[Request], dict[str, Any]],
) -> None:
    @app.get("/publicaties", response_class=HTMLResponse, include_in_schema=False)
    def active_publications(request: Request) -> HTMLResponse:
        return publish_readiness_ui_v1.active_publications_page(state, require(request))


def install_document_release_route(
    app: FastAPI, state: OperationsConsole, *, require: Callable[[Request], dict[str, Any]],
) -> None:
    @app.post("/publish/document-release")
    def publish_document_release(
        request: Request,
        snapshot_id: str = Form(...),
        publish_confirmed: str = Form(""),
        expected_document_revision: str = Form(""),
    ) -> RedirectResponse:
        account = require(request)
        if publish_confirmed != "yes":
            raise ConsoleError("publish_confirmation_required")
        with diagnostic_phase("publish_commit"):
            kwargs = {"expected_document_revision": expected_document_revision} if expected_document_revision else {}
            result = state.publish(actor_id=account["account_id"], snapshot_id=snapshot_id, **kwargs)
        if result.get("status") != "PASS":
            blockers = result.get("blockers") or ["object_tuple_required"]
            raise ConsoleError(str(blockers[0]))
        return RedirectResponse("/publish?published=yes", status_code=303)
