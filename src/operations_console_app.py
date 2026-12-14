"""FastAPI HTML surface for the internal operations console.

Task-oriented researcher door over the knowledge kernel (Protocol v2.9).
Not the Product API, not a care-app frontend, and not a public website.
Chat is not a room.
"""
from __future__ import annotations

from src.request_diagnostics_v1 import diagnostic_phase, note_handled_error

import os
import re
from typing import Any
from urllib.parse import urlencode, urlsplit

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from src.documents.document_status_v1 import DOCUMENT_STATUS_LABELS
from src.review.review_structure_ui_v1 import install_review_structure_routes
from src.settings.api_access_v1 import ApiAccessStoreError, PostgresApiAccessStore
from src.settings.settings_ui_v1 import install_settings_routes
from src.vorming.knowledge_materialisation_v1 import source_reconstruction_scope
from src.review.first_review_card_ui_v1 import _render_review_card
from src.review.review_room_ui_v1 import _render_review_room
from src.review.second_review_ui_v1 import install_second_review_route
from src.settings.document_insight_ui_v1 import install_document_insight_routes
from src.vorming.processing_evidence_store_v1 import read_processing_evidence
from src.review.review_disposition_choices_ui_v1 import conflict_message as disposition_conflict_message
from src.documents.document_tree_ui_v1 import install_document_routes
from src.ingest.ingest_limits_v1 import install_ingest_limits
from src.ingest.ingest_ui_v1 import FILENAME_HINT, install_ingest_routes
from src.operations_console_v1 import (
    CONSOLE_VERSION,
    ConsoleError,
    OperationsConsole,
    SNAPSHOT_OBJECT_WRITE_CONFLICT,
)
from src.review.review_source_ui_v1 import install_review_source_routes
from src.review.source_group_ui_v1 import install_source_group_routes
from src.review.review_submit_ui_v1 import install_review_submit_route
from src.console_accounts_ui_v1 import install_account_routes, install_session_routes
from src.console_help_ui_v1 import install_console_info, install_task_instructions
from src.console_home_ui_v1 import install_home_routes
from src.publication.publication_store_error_v1 import CanonicalPublicationStoreError
from src.workflows.workflow_documents_postgres_v1 import WorkflowDocumentStoreError
from src.console_presentation_v1 import BRAND_DIR, COOKIE, ERROR_COPY, STATUS_LABELS, _esc, _nav, _page

SERVICE_VERSION = CONSOLE_VERSION


STATUS_LABELS.update(DOCUMENT_STATUS_LABELS)


def create_console_app(
    console: OperationsConsole,
    *,
    trusted_origin: str | None = None,
    api_access_store: Any | None = None,
) -> FastAPI:
    state = console
    install_ingest_limits(state)
    from src.console_entra_v1 import install_entra
    entra = install_entra(state, trusted_origin)
    access_store = api_access_store
    access_store_error = ""
    selected_access_mode = str(os.getenv("METIS_API_ACCESS_STORE", "legacy") or "legacy").strip().lower()
    if access_store is None and selected_access_mode == "postgres":
        try:
            access_store = PostgresApiAccessStore()
            access_store.verify_schema()
        except ApiAccessStoreError as exc:
            access_store_error = str(exc)
    app = FastAPI(
        title="V&VN Data Services Internal Operations Console",
        version=SERVICE_VERSION,
        description="Internal researcher/reviewer console. Not the Product API. Chat is not a room.",
    )
    if BRAND_DIR.is_dir():
        app.mount("/brand", StaticFiles(directory=str(BRAND_DIR)), name="brand")

    expected_origin = ""
    if trusted_origin is not None:
        parsed = urlsplit(str(trusted_origin).strip())
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path not in {"", "/"}
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("console_trusted_origin_invalid")
        expected_origin = f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"

    @app.middleware("http")
    async def require_same_origin(request: Request, call_next):
        if expected_origin and request.url.path != "/mcp" and request.method.upper() in {"POST", "PUT", "PATCH", "DELETE"}:
            supplied = str(request.headers.get("origin") or "").strip().lower().rstrip("/")
            if supplied != expected_origin:
                return HTMLResponse(
                    "Cross-origin request blocked.",
                    status_code=403,
                )
        return await call_next(request)

    if entra is not None:
        from src.console_entra_routes_v1 import install_entra_routes
        install_entra_routes(app, state, entra, render_page=_page)

    def _current(request: Request) -> dict[str, Any] | None:
        scoped = getattr(request.state, 'view_check_account', None)
        if scoped is not None:
            return scoped
        token = request.cookies.get(COOKIE)
        try:
            return state.session_account(token)
        except ConsoleError as exc:
            if exc.code == "workflow_identity_unavailable":
                raise
            return None

    def _require(request: Request) -> dict[str, Any]:
        account = _current(request)
        if not account:
            raise ConsoleError("not_authenticated")
        return account

    @app.middleware("http")
    async def source_read_calculation(request: Request, call_next):
        if request.method == "GET":
            with source_reconstruction_scope(reuse_existing=True):
                return await call_next(request)
        return await call_next(request)

    from src.vorming.source_selection_ui_v1 import install as install_source_selection
    source_dispatcher = install_source_selection(app, state, _require, _page, _nav, _esc)
    # The controlled stop stays until the old AI start and worker paths are retired (#1017).
    from src.vorming.prose_transition_api_v1 import install as install_prose_transition
    install_prose_transition(app, state, _require)
    from src.vorming.human_annotation_ui_v1 import install as install_annotations
    install_annotations(app, state, _require, _page, _nav, _esc, dispatcher=source_dispatcher)
    from src.documents.test_document_deletion_ui_v1 import install as install_test_document_deletion
    install_test_document_deletion(app, state, _require, _page, _nav, _esc)

    from src.settings.metis_mcp_v1 import install_mcp
    install_mcp(app, state, entra, expected_origin, require_account=_require, render_page=_page, nav=_nav)
    from src.telemetry.routes import install_telemetry_routes
    install_telemetry_routes(app, require_account=_require)
    from src.settings.insight_v1 import install_insight_routes
    install_insight_routes(app, state, require_account=_require, render_page=_page, nav=_nav)
    from src.settings.view_check import install as install_view_checks
    install_view_checks(app, state, _require, _page, _nav)
    from src.care_companion_v1 import install as install_care_companion
    install_care_companion(app, state, _require)

    @app.exception_handler(ConsoleError)
    async def console_errors(_request: Request, exc: ConsoleError) -> HTMLResponse:
        # Only the body read is async; the session lookup and page rendering
        # are synchronous and must not hold the single worker's event loop.
        submitted_revision = None
        if (exc.code == SNAPSHOT_OBJECT_WRITE_CONFLICT and _request.url.path in {
                '/review/source-exclusions', '/review/source-group', '/review/source-group/reset'}):
            form = await _request.form()
            submitted_revision = str(form.get('snapshot_revision') or '')
        return await run_in_threadpool(_console_error_page, _request, exc, submitted_revision)

    def _console_error_page(_request: Request, exc: ConsoleError, submitted_revision: str | None) -> HTMLResponse:
        from src.console_entra_routes_v1 import identity_unavailable_response
        from src.request_diagnostics_v1 import current_request_id
        if exc.code == "workflow_document_unavailable":
            from src.request_diagnostics_v1 import note_handled_exception
            note_handled_exception(exc)
        else:
            note_handled_error(exc.code)
        if exc.code == "workflow_identity_unavailable":
            return identity_unavailable_response(_page)
        try:
            account = _current(_request)
        except ConsoleError:
            return identity_unavailable_response(_page)
        status = 401 if exc.code in {"not_authenticated", "invalid_credentials"} else 403 if "role_required" in exc.code or exc.code in {"entra_access_denied", "entra_local_auth_disabled"} else 400
        if submitted_revision is not None:
            from src.review.review_passage_read_v1 import PREFIX
            if submitted_revision.startswith(PREFIX):
                status = 409
        message = disposition_conflict_message(exc) or ERROR_COPY.get(exc.code, "Metis kon deze actie niet afronden. Controleer de huidige status voordat je opnieuw probeert. Blijft dit gebeuren? Meld het bij de beheerder.")
        filename_error = exc.code == "invalid_store_path" and _request.url.path == "/ingest"
        hint = f'<p class="field-help">{_esc(FILENAME_HINT)}</p>' if filename_error else ""
        processing_details = ""
        if account and exc.code.startswith("pre_review_llm_"):
            diagnostic = getattr(exc, "pre_review_diagnostics", {})
            reason = str(diagnostic.get("reason_code") or "")
            reference = str(diagnostic.get("reference") or "")
            if re.fullmatch(r"(?:semantic|recommendation|source_bound)_[a-z_]{1,100}", reason):
                processing_details += f'<p>Validatiereden: <code>{_esc(reason)}</code></p>'
            if re.fullmatch(r"[a-f0-9]{32}", reference):
                processing_details += f'<p>Verwerkingsreferentie: <code>{reference}</code></p>'
        back = (
            '<p><a href="/ingest">Terug naar Inleveren</a></p>'
            if _request.url.path == "/ingest" and account
            else '<p><a href="/">Naar mijn startpagina</a></p>' if account
            else '<p><a href="/login">Naar aanmelden</a></p>'
        )
        if account and _request.url.path == "/review/participants":
            document = _request.query_params.get("document") or getattr(_request.state, "review_participation_document", "")
            back = '<p><a href="/review?work=all">Terug naar reviewoverzicht</a></p>'
            if document:
                back += f'<p><a href="/review/participants?{_esc(urlencode({"document": document}))}">Terug naar deelnemersbeheer</a></p>'
        technical_details = (
            f'<details><summary>Technische informatie voor de beheerder</summary><code>{_esc(exc.code)}</code>{processing_details}</details>'
            if _request.url.path.startswith("/inzicht") else ""
        )
        if not technical_details and (exc.code.startswith(("pre_review_", "processing_"))):
            message = "De verwerking is niet beschikbaar. Deze taak kan nu niet worden uitgevoerd."
        body = _page(
            f"""
            {_nav(account)}
            <section class="room">
              <h1>Actie niet uitgevoerd</h1>
              <div class="banner err" data-error-code="{_esc(exc.code)}" data-request-id="{_esc(current_request_id() or "")}">{_esc(message)}</div>
              {hint}
              {technical_details}
              {back}
            </section>
            """
        )
        return HTMLResponse(body, status_code=status)

    install_home_routes(
        app, state, entra, current=_current,
        document_error=WorkflowDocumentStoreError, publication_error=CanonicalPublicationStoreError,
    )

    @app.get("/publicaties", response_class=HTMLResponse, include_in_schema=False)
    def active_publications(request: Request) -> HTMLResponse:
        from src.publication.publish_readiness_ui_v1 import active_publications_page

        return active_publications_page(state, _require(request))

    install_task_instructions(app, require=_require)

    install_settings_routes(
        app, state=state, require=_require,
        access_store=access_store, access_store_error=access_store_error,
    )

    install_console_info(app, require=_require)

    install_session_routes(app, state, entra)

    install_ingest_routes(app, state, require=_require)

    install_document_routes(app, state, require=_require)

    install_document_insight_routes(app, state, require=_require, read_evidence=read_processing_evidence)

    install_review_source_routes(app, state, require=_require)

    install_review_submit_route(app, state, require=_require, render_review_card=_render_review_card)

    install_source_group_routes(app, state, require=_require)

    install_review_structure_routes(app, state, require=_require, render_review_room=_render_review_room)

    install_second_review_route(app, state, require=_require)

    @app.post("/publish/document-release")
    def publish_document_release(
        request: Request,
        snapshot_id: str = Form(...),
        publish_confirmed: str = Form(""),
        expected_document_revision: str = Form(""),
    ) -> RedirectResponse:
        account = _require(request)
        if publish_confirmed != "yes":
            raise ConsoleError("publish_confirmation_required")
        with diagnostic_phase("publish_commit"):
            kwargs = {"expected_document_revision": expected_document_revision} if expected_document_revision else {}
            result = state.publish(actor_id=account["account_id"], snapshot_id=snapshot_id, **kwargs)
        if result.get("status") != "PASS":
            blockers = result.get("blockers") or ["object_tuple_required"]
            raise ConsoleError(str(blockers[0]))
        return RedirectResponse("/publish?published=yes", status_code=303)

    install_account_routes(app, state, entra, require=_require)

    from src.request_diagnostics_v1 import deployed_commit as _deployed_commit

    @app.get("/health")
    def health() -> dict[str, Any]:
        from src.console_release_v1 import console_release
        return {
            "status": "ok",
            "service": "operations-console",
            "version": SERVICE_VERSION,
            "product_version": console_release()["version"],
            "deployed_commit": _deployed_commit() or "not_recorded",
            "product_api": False,
            "chat_room": False,
            "nurse_frontend": False,
        }

    from src.settings.quality_metrics_app_v1 import install_quality_routes
    from src.settings.insight_v1 import insight_tabs
    install_quality_routes(app, state, _require, _page, nav=_nav, tabs=insight_tabs)
    from src.review.decision_review_ui_v1 import install_decision_review_routes
    install_decision_review_routes(app, state, _require, _page)
    from src.review.review_participation_ui_v1 import install_routes as install_participation_routes
    install_participation_routes(app, state, _require, _page)
    return app
