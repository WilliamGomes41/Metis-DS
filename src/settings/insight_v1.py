"""Inzicht: one room for system telemetry, work quality, document diagnostics and checks.

Presentation and read-only projections only. Every tab reuses an existing owner:
telemetry (``src/telemetry``), the quality measurement (``quality_metrics_app_v1.
quality_view``: same capture, scope and immutable report store), processing
status and diagnostics (``OperationsConsole.processing_status``,
``processing_diagnostics_v1``). No new authority, no writes beyond the existing
quality report store.
"""
from __future__ import annotations

import time
import logging
from html import escape
from typing import Any, Callable
from urllib.parse import urlencode

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

TABS = (("systeem", "Systeem"), ("kwaliteit", "Kwaliteit & werkproces"),
        ("documenten", "Documenten"), ("controles", "Controles"))
_HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
MAX_DOCUMENTS = 200
# Documents examined per request when a state filter is active; the cursor continues the scan.
MAX_SCAN = 1000
DIAGNOSTIC_BATCH_SIZE = 50
NOTICE_TIME_BUDGET_SECONDS = 4.0
LOG = logging.getLogger(__name__)
DOCUMENT_STATES = ("blocked", "errors", "retry", "attention")


def insight_tabs(current: str) -> str:
    """The shared tab bar; links so it also works on pages outside /inzicht."""
    items = "".join(
        f'<a href="/inzicht?tab={key}" data-tab="{key}" role="tab"'
        f'{" aria-selected=\"true\" aria-current=\"page\"" if key == current else " aria-selected=\"false\""}>'
        f'{escape(label)}</a>' for key, label in TABS)
    return _TAB_STYLE + f'<nav class="insight-tabs" role="tablist" aria-label="Inzicht">{items}</nav>'


# Travels with the tab bar so the shared console stylesheet stays unchanged.
_TAB_STYLE = """<style>
.insight-tabs { display:flex; gap:2px; flex-wrap:wrap; border-bottom:1px solid var(--line); margin:14px 0 18px; }
.insight-tabs a { padding:10px 16px; color:var(--muted); text-decoration:none; font-weight:600; border-bottom:3px solid transparent; margin-bottom:-1px; border-radius:8px 8px 0 0; }
.insight-tabs a:hover { color:var(--text); background:var(--water-soft); }
.insight-tabs a[aria-selected="true"] { color:var(--text); border-bottom-color:var(--water); }
.insight-tabs a:focus-visible { outline:2px solid var(--water); outline-offset:2px; }
</style>"""


_DIAGNOSIS_UNFINISHED_STATES = frozenset({"failed", "expired", "interrupted", "incomplete_budget"})


def _authorized_documents(state, account, documents) -> list[dict[str, Any]]:
    """Processing scope plus publishers' existing publication document list."""
    roles = set(account.get("roles") or [])
    rows = []
    for envelope in documents:
        if roles & {"researcher", "publisher"} or ("reviewer" in roles and account["account_id"] in (envelope.get("named_reviewers") or [])):
            rows.append(envelope)
    return rows


def _matches_document(envelope: dict[str, Any], query: str) -> bool:
    from src.request_diagnostics_v1 import doc_ref
    sid = envelope["snapshot_id"]
    return any(query in str(value or "").lower() for value in (envelope.get("title"), sid, doc_ref(sid)))


def _telemetry_by_document(since: float) -> tuple[dict[str, dict[str, int]], bool]:
    """Requests and errors per doc_ref since ``since``, and whether the bounded read was partial."""
    from src.telemetry.analysis import build_requests
    from src.telemetry.hub import recent_events
    events, partial = recent_events(since)
    requests, _other = build_requests(events)
    now = time.time()
    counts: dict[str, dict[str, int]] = {}
    for request in requests.values():
        if request.doc_ref and request.started >= since:
            row = counts.setdefault(request.doc_ref, {"requests": 0, "errors": 0})
            row["requests"] += 1
            row["errors"] += int(request.state(now) in ("error", "aborted"))
    return counts, partial


def _state_matches(row: dict[str, Any], state_filter: str) -> bool:
    return (not state_filter or (state_filter == "blocked" and (bool(row["blocked"]) or row.get("processing_blocked")))
            or (state_filter == "errors" and bool(row["telemetry"]["errors"]))
            or (state_filter == "retry" and row["retry_allowed"])
            or (state_filter == "attention" and (row.get("processing_blocked") or (row.get("processing_access") and row["blocked"] is None)
                or bool(row["blocked"]) or bool(row["telemetry"]["errors"]))))


def documents_projection(state, account, *, query: str = "", state_filter: str = "", offset: int = 0,
                         limit: int = MAX_DOCUMENTS, scan_limit: int | None = None, partial_on_error: bool = False) -> dict[str, Any]:
    """One page of authorized documents; search and state filter run over the whole authorized list.

    ``offset`` and ``next_offset`` index the searched authorized list. Without a state
    filter ``total`` is exact; with one it is unknown until the scan reaches the end.
    """
    from src.console_read_operations_v1 import document_overview_operation
    from src.workflows.workflow_transaction_v1 import workflow_read_transaction
    from src.workflows.workflow_documents_postgres_v1 import WorkflowDocumentStoreError
    started = time.monotonic()
    with document_overview_operation(state, account, scan_limit=scan_limit) as (actor, inputs):
        window = _document_window(inputs, actor, query, state_filter, offset, limit)
        authorized, offset, limit, scan_end = window
        if not partial_on_error:
            try:
                with workflow_read_transaction(state.workflow_document_store):
                    inputs.select([e["snapshot_id"] for e in authorized[offset:scan_end]
                                   if _processing_access(actor, e)])
            except WorkflowDocumentStoreError as exc:
                from src.operations_console_v1 import ConsoleError
                raise ConsoleError('workflow_document_unavailable') from exc
    # Canonical storage and telemetry run after workflow SQL closes.
    if not partial_on_error:
        inputs.select_publication([e["snapshot_id"] for e in authorized[offset:scan_end]
                                   if _processing_access(actor, e)])
    if partial_on_error:
        return _notice_documents_page(inputs, actor, window=window, state_filter=state_filter,
                                      deadline=started + NOTICE_TIME_BUDGET_SECONDS)
    return _documents_page(inputs, actor, state_filter=state_filter, window=window)


def _processing_access(account, envelope):
    roles = set(account.get("roles") or [])
    return "researcher" in roles or ("reviewer" in roles and account["account_id"] in (envelope.get("named_reviewers") or []))


def _document_window(inputs, account, query, state_filter, offset, limit):
    query = query.strip().lower()
    authorized = [e for e in _authorized_documents(inputs.state, account, inputs.documents)
                  if not query or _matches_document(e, query)]
    offset, limit = max(0, offset), max(1, min(limit, MAX_DOCUMENTS))
    scan_end = min(len(authorized), offset + (MAX_SCAN if state_filter in DOCUMENT_STATES else limit))
    return authorized, offset, limit, scan_end


def _documents_page(inputs, account, *, query="", state_filter="", offset=0, limit=MAX_DOCUMENTS, window=None):
    authorized, offset, limit, scan_end = window or _document_window(inputs, account, query, state_filter, offset, limit)
    state_filter = state_filter if state_filter in DOCUMENT_STATES else ""
    telemetry, partial = _telemetry_by_document(time.time() - 86400) if offset < len(authorized) else ({}, False)
    rows, position = [], offset
    while position < scan_end and len(rows) < limit:
        envelope = authorized[position]
        position += 1
        if envelope["snapshot_id"] in getattr(inputs, "missing_snapshots", set()):
            continue
        row = _document_row(inputs, account, envelope, telemetry)
        if _state_matches(row, state_filter):
            rows.append(row)
    return {"documents": rows, "total": None if state_filter or inputs.metadata_partial else len(authorized), "offset": offset,
            "limit": limit, "next_offset": position if position < len(authorized) else None,
            "telemetry_partial": partial, "metadata_partial": inputs.metadata_partial}


def _notice_documents_page(inputs, account, *, window, state_filter, deadline):
    """Independent bounded SQL batches, with external work between transactions.

    Earlier successful batches survive a failed/expired batch. next_offset points
    to the first unexamined row, so failure never masquerades as an empty success.
    Each batch has its own SQL snapshot; no cross-batch atomicity is claimed.
    """
    from src.workflows.workflow_transaction_v1 import workflow_read_transaction
    from src.workflows.workflow_documents_postgres_v1 import WorkflowDocumentStoreError
    authorized, offset, limit, scan_end = window
    position, rows = offset, []
    telemetry, telemetry_partial = None, False
    diagnostic_partial = False
    while position < scan_end and len(rows) < limit:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            diagnostic_partial = True
            LOG.warning("document_diagnostic_budget_exhausted")
            break
        batch = authorized[position:min(scan_end, position + DIAGNOSTIC_BATCH_SIZE)]
        ids = [e["snapshot_id"] for e in batch if _processing_access(account, e)]
        try:
            if ids:
                with workflow_read_transaction(inputs.state.workflow_document_store) as con:
                    # Lower the existing statement limit to this operation's remainder.
                    con.execute("SELECT set_config('statement_timeout', %s, true)",
                                (str(max(1, min(5000, int(remaining * 1000)))),))
                    inputs.select(ids)
        except WorkflowDocumentStoreError:
            diagnostic_partial = True
            LOG.warning("document_diagnostic_batch_unavailable")
            break
        inputs.select_publication(ids)
        if telemetry is None:
            telemetry, telemetry_partial = _telemetry_by_document(time.time() - 86400)
        for envelope in batch:
            position += 1
            if envelope["snapshot_id"] in inputs.missing_snapshots:
                continue
            row = _document_row(inputs, account, envelope, telemetry)
            if _state_matches(row, state_filter):
                rows.append(row)
                if len(rows) >= limit:
                    break
    return {"documents": rows, "total": None, "offset": offset, "limit": limit,
            "next_offset": position if diagnostic_partial or position < len(authorized) else None,
            "telemetry_partial": telemetry_partial, "metadata_partial": inputs.metadata_partial,
            "diagnostic_partial": diagnostic_partial}


def _document_row(inputs, account, envelope: dict[str, Any], telemetry: dict[str, dict[str, int]]) -> dict[str, Any]:
    from src.operations_console_v1 import stored_processing_blocked
    from src.request_diagnostics_v1 import doc_ref
    sid = envelope["snapshot_id"]
    roles = set(account.get("roles") or [])
    processing_access = "researcher" in roles or ("reviewer" in roles and account["account_id"] in envelope.get("named_reviewers", []))
    if processing_access:
        status, diagnostics = inputs.status_and_diagnostics(envelope)
    else:
        status, diagnostics = {}, {"blocked_candidate_count": None, "by_reason_code": {}}
    ref = doc_ref(sid)
    reasons = list((diagnostics.get("by_reason_code") or {}).items())[:3]
    return {
        "snapshot_id": sid, "doc_ref": ref, "title": envelope.get("title") or sid,
        "version": envelope.get("version"), "class": envelope.get("class"),
        "state": status.get("state") or envelope.get("state"),
        "code": status.get("error_code") or status.get("reason_code"),
        "retry_allowed": bool(status.get("retry_allowed")),
        "blocked": diagnostics.get("blocked_candidate_count"),
        "processing_access": processing_access,
        "processing_blocked": stored_processing_blocked(envelope),
        "reasons": [{"code": code, "count": values.get("candidate_count")} for code, values in reasons],
        "telemetry": telemetry.get(ref or "", {"requests": 0, "errors": 0}),
        "named_reviewer": account["account_id"] in (envelope.get("named_reviewers") or []),
    }


def quality_projection(view: dict[str, Any]) -> dict[str, Any]:
    from collections import Counter
    from src.request_diagnostics_v1 import doc_ref
    report = view["report"]
    changed: Counter = Counter()
    for row in report["routes"].values():
        changed.update(row.get("changed_fields") or {})
    trend = []
    # Only reports over the same cohort filters and measurement definition form one series.
    comparable = [record for record in view["history"]
                  if record["report"].get("filters") == report["filters"]
                  and record["report"].get("definition_version") == report["definition_version"]]
    for record in sorted(comparable, key=lambda r: r["report"]["as_of"])[-40:]:
        old = record["report"]
        routes = old.get("routes") or {}
        trend.append({"as_of": old["as_of"], "open_passages": old.get("open_passages"),
                      "cohort_size": old.get("cohort_size"), "calculation_id": record["calculation_id"],
                      "direct_rate": {route: (row or {}).get("direct_rate") for route, row in routes.items()}})
    return {
        "calculation_id": view["record"]["calculation_id"], "as_of": report["as_of"],
        "calculated_at": view["record"]["completed_at"],
        "definition_version": report["definition_version"], "filters": report["filters"],
        "cohort_size": report["cohort_size"], "open_passages": report.get("open_passages"),
        "oldest_unfinished_source_days": report.get("oldest_unfinished_source_days"),
        "publication": report["publication_duration_seconds"], "burden": report["burden"],
        "routes": report["routes"], "changed_fields": dict(changed),
        "processing_runs": report.get("processing_runs") or {},
        "documents": [{**{k: doc.get(k) for k in ("title", "route", "open_passages", "source_age_days",
                                                   "processing_blocker", "interactions", "object_decisions",
                                                   "object_count", "high_risk_objects", "run_count")},
                       "snapshot_id": doc["snapshot_id"], "doc_ref": doc_ref(doc["snapshot_id"])}
                      for doc in report["documents"]],
        "definitions": report["definitions"], "limitations": report["limitations"],
        "readiness_reason": report["readiness_duration"]["reason"],
        "clinical_reason": report["clinical_errors"]["reason"],
        "trend": trend,
    }


def install_insight_routes(app: FastAPI, state, *, require_account: Callable[[Request], dict],
                           render_page: Callable[..., str], nav: Callable[..., str]) -> None:
    from src.settings.quality_metrics_app_v1 import quality_store, quality_view
    from src.settings.quality_scope_v1 import QualityViewError, validate_filters
    from src.telemetry.page import insight_body

    @app.get("/inzicht", response_class=HTMLResponse)
    def insight(request: Request) -> HTMLResponse:
        account = require_account(request)
        tab = request.query_params.get("tab") or "systeem"
        tab = tab if tab in dict(TABS) else "systeem"
        if tab == "kwaliteit" and request.query_params.get("view") == "table":
            return app.state.insight_quality_table(request)
        html = render_page(nav(account, "settings") + insight_body(insight_tabs(tab), tab), title="Inzicht — Metis")
        return HTMLResponse(html, headers=_HEADERS)

    @app.get("/inzicht/document", include_in_schema=False)
    def legacy_document_evidence(request: Request, document: str = "") -> RedirectResponse:
        from src.operations_console_v1 import ConsoleError
        from src.vorming.source_selection_authorization_v1 import authorize_account

        account = require_account(request)
        if not document:
            raise ConsoleError("unknown_document")
        envelope = state._envelope(document)
        if not _processing_access(account, envelope) and "publisher" in account["roles"]:
            return RedirectResponse("/publish?" + urlencode({"document": document}) + "#bewijs",
                                    status_code=303, headers=_HEADERS)
        authorize_account(account, envelope)
        params = {"document": document}
        for key in ("attempt", "origin_request", "view_check"):
            if key in request.query_params:
                params[key] = request.query_params[key]
        return RedirectResponse("/tree?" + urlencode(params), status_code=303, headers=_HEADERS)

    @app.get("/inzicht/api/quality")
    def insight_quality(request: Request) -> JSONResponse:
        requested = request.query_params.get("report")
        if not requested and request.query_params.get("analysis") != "review":
            return app.state.insight_workprocess_api(request)
        account = require_account(request)
        store = getattr(app.state, "quality_store", None) or quality_store(state)
        try:
            filters = validate_filters(request.query_params)
            view = quality_view(state, store, account, filters, request.query_params.get("report"))
        except QualityViewError as exc:
            return JSONResponse({"error": exc.reason}, status_code=exc.status, headers=_HEADERS)
        result = quality_projection(view)
        if 'open_passages' not in view['report']:
            # Historical reports retain their original definition, including their passage count.
            result.pop('open_passages')
            result.pop('oldest_unfinished_source_days')
            result['definitions'] = {key: value for key, value in result['definitions'].items() if key != 'open'}
            for doc in result['documents']:
                doc.pop('open_passages', None)
                doc.pop('source_age_days', None)
            for previous in result['trend']:
                previous.pop('open_passages', None)
        return JSONResponse(result, headers=_HEADERS)

    @app.get("/inzicht/api/documents")
    def insight_documents(request: Request) -> JSONResponse:
        account = require_account(request)
        params = request.query_params
        try:
            offset, limit = int(params.get("offset") or 0), int(params.get("limit") or MAX_DOCUMENTS)
        except ValueError:
            return JSONResponse({"error": "Ongeldige pagina"}, status_code=400, headers=_HEADERS)
        page = documents_projection(state, account, query=(params.get("q") or "")[:120],
                                    state_filter=params.get("state") or "", offset=offset, limit=limit)
        return JSONResponse(page, headers=_HEADERS)
