"""Shared lifecycle-status presentation for existing workflow room cards.

Lifecycle calculation remains in backend policy. This module supplies the
current request with one combined derived read model.
"""
from __future__ import annotations

import asyncio
from contextvars import ContextVar
from typing import Any, Callable

from fastapi import FastAPI, Request

from src.console_error import ConsoleError
from src.vorming.knowledge_materialisation_v1 import source_reconstruction_scope


_LIFECYCLE_BY_SNAPSHOT: ContextVar[dict[str, dict[str, str]]] = ContextVar(
    "document_lifecycle_by_snapshot",
    default={},
)
# Publish derives its label from the readiness result it already needs for the
# action card. Evaluating readiness here would run every gate twice.
_STATUS_PATHS = frozenset({"/tree", "/review"})


def current_document_lifecycle_status(snapshot_id: str) -> dict[str, str] | None:
    """Return the request-local presentation status when middleware populated it."""
    row = _LIFECYCLE_BY_SNAPSHOT.get().get(str(snapshot_id or ""))
    return dict(row) if row else None


def install_document_status_ui(app: FastAPI, console: Any, *, session_cookie_name: str) -> None:
    """Make the batched lifecycle statuses available during the request."""
    if getattr(app.state, "document_status_ui_v1", False):
        return

    def read_status_context(
        session_token: str | None,
    ) -> tuple[dict[str, dict[str, str]] | None, Any]:
        try:
            console.session_account(session_token)
        except ConsoleError:
            return None, None

        lifecycle_by_snapshot: dict[str, dict[str, str]] = {}
        publication_batch = None
        publication_batch_var = console._tree_publication_batch
        publication_batch_token = publication_batch_var.set(None)
        try:
            # Every supported runtime has the PostgreSQL aggregate. Failure is
            # explicit; never replace it with an empty map or a readiness scan.
            lifecycle_by_snapshot = {
                str(snapshot_id): dict(row)
                for snapshot_id, row in console.list_document_lifecycle_statuses().items()
            }
            publication_batch = publication_batch_var.get()
        finally:
            publication_batch_var.reset(publication_batch_token)
        return lifecycle_by_snapshot, publication_batch

    @app.middleware("http")
    async def document_status_context(request: Request, call_next: Callable[..., Any]):
        with source_reconstruction_scope(reuse_existing=True):
            return await document_status_calculation(request, call_next)

    async def document_status_calculation(request: Request, call_next):
        if (request.url.path == '/review' and request.query_params.get('document')
                and request.query_params.get('receipt_interaction') and request.query_params.get('receipt_object')):
            return await call_next(request)
        if request.url.path == '/review' and request.query_params.get('document') and not any(
                request.query_params.get(key) for key in ('object', 'task', 'after')):
            # The selected card reads its own lifecycle, after authorization.
            return await call_next(request)
        if (request.url.path == '/review' and not request.query_params.get('document')
                and request.query_params.get('work', 'mine') == 'mine'):
            account = getattr(request.state, 'view_check_account', None)
            if account is None:
                try:
                    account = await asyncio.to_thread(console.session_account, request.cookies.get(session_cookie_name))
                except ConsoleError:
                    return await call_next(request)
            if 'reviewer' in account.get('roles', []):
                # Only the personal workboard captures its visible documents.
                # All-trajectories/publisher views retain the batched context.
                return await call_next(request)
        if request.url.path not in _STATUS_PATHS:
            return await call_next(request)

        lifecycle_by_snapshot, publication_batch = await asyncio.to_thread(
            read_status_context,
            request.cookies.get(session_cookie_name),
        )
        if lifecycle_by_snapshot is None:
            return await call_next(request)

        publication_batch_var = getattr(console, "_tree_publication_batch", None)
        publication_batch_token = (
            publication_batch_var.set(publication_batch)
            if isinstance(publication_batch_var, ContextVar)
            else None
        )
        token = _LIFECYCLE_BY_SNAPSHOT.set(lifecycle_by_snapshot)
        try:
            return await call_next(request)
        finally:
            _LIFECYCLE_BY_SNAPSHOT.reset(token)
            if publication_batch_token is not None:
                publication_batch_var.reset(publication_batch_token)

    app.state.document_status_ui_v1 = True
