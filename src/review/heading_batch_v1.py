"""Review command for atomic confirmation of selected headings."""
from __future__ import annotations

import logging
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from copy import deepcopy
from typing import Any, Iterable, Iterator

from src.console_error import ConsoleError, SNAPSHOT_OBJECT_WRITE_CONFLICT
from src.integrity_kernel import stamp_canonical_hashes
from src.review.beslisboom_path_v1 import review_path_for_klasse
from src.review.four_eyes_v1 import mark_four_eyes_on_object
from src.review.knowledge_path_v1 import is_structural_projection
from src.review.review_command_state_v1 import active_review_command
from src.review.review_command_v1 import execute_review_batch
from src.review.review_duty_v1 import reviewer_route_for
from src.review.review_lane_v1 import review_lane
from src.review.review_ledger import buffer_events
from src.workflows.store_command_v1 import owned_store_command
from src.workflows.workflow_transaction_v1 import bind_workflow_stores, workflow_transaction


STRUCTURE_CONFIRMATION = ContextVar("metis_structure_confirmation", default=False)


def confirm_heading_batch(
    console,
    *,
    actor_id: str,
    snapshot_id: str,
    object_ids: Iterable[str],
    expected_revision: str | None = None,
    interaction_evidence: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Confirm structure using the existing review authority and four-eyes rules."""
    selection = list(dict.fromkeys(str(oid).strip() for oid in object_ids if str(oid).strip()))
    submitted = {
        "actor_id": actor_id,
        "snapshot_id": snapshot_id,
        "object_ids": selection,
        "expected_revision": expected_revision,
        "interaction_evidence": interaction_evidence,
    }
    if (selection and getattr(console, "_metis_workflow_review_authority", False)
            and active_review_command(console) is None and owned_store_command(console) is None):
        # The executor checks the current reviewer under the authorization and
        # document locks, then owns the native commit (or rollback) of the batch.
        return execute_review_batch(
            console, submitted, lambda batch: _confirm_selected(console, **batch), headings=True,
        )
    return _confirm_selected(console, **submitted)


def _confirm_selected(
    console, *, actor_id, snapshot_id, object_ids, expected_revision, interaction_evidence,
) -> list[dict[str, Any]]:
    with _heading_batch_mutation(console, snapshot_id):
        console._require_role(
            actor_id, "reviewer", current=True,
            key_share=active_review_command(console, snapshot_id) is not None,
        )
        if not object_ids:
            raise ConsoleError("fast_lane_heading_required")
        if expected_revision is not None and console.objects_revision(snapshot_id) != expected_revision:
            raise ConsoleError(
                SNAPSHOT_OBJECT_WRITE_CONFLICT, current_revision=console.objects_revision(snapshot_id),
            )
        review_path = review_path_for_klasse(console._envelope(snapshot_id)["class"])
        structure_type = "path" if review_path == "boom" else "heading"
        current = {row["object_id"]: row for row in console.snapshot_objects(snapshot_id)}
        bindings = console.object_review_bindings(snapshot_id)
        for object_id in object_ids:
            target = current.get(object_id)
            if target is None:
                raise ConsoleError("unknown_object")
            if review_path == "boom":
                route = reviewer_route_for(
                    target,
                    review_path=review_path,
                    reviewer_id=actor_id,
                    bindings=bindings,
                )
                acceptable = bool(
                    route
                    and route.get("actionable")
                    and route.get("canonical_task") == "structure"
                )
            else:
                    acceptable = (
                    review_lane(target, review_path=review_path) == "fast"
                    and is_structural_projection(target)
                )
            if not acceptable:
                raise ConsoleError("fast_lane_heading_required")
        updated: list[dict[str, Any]] = []
        pin = expected_revision
        for object_id in object_ids:
            token = STRUCTURE_CONFIRMATION.set(review_path != "boom")
            try:
                rows = console.review_object(
                    actor_id=actor_id,
                    snapshot_id=snapshot_id,
                    object_id=object_id,
                    decision="approve",
                    confirmed_object_type=structure_type,
                    expected_revision=pin,
                    interaction_evidence=interaction_evidence,
                )
            finally:
                STRUCTURE_CONFIRMATION.reset(token)
            if pin is not None:
                pin = console.objects_revision(snapshot_id)
            refreshed = next(row for row in rows if row["object_id"] == object_id)
            mark_four_eyes_on_object(refreshed, confirmed_type="heading")
            stamp_canonical_hashes(refreshed)
            updated.append(deepcopy(refreshed))
        return updated


@contextmanager
def _heading_batch_mutation(console, snapshot_id: str) -> Iterator[None]:
    if not getattr(console, "_metis_workflow_review_authority", False):
        boundary = _document_batch_transaction if hasattr(console, "workflow_document_store") else _working_revision
        with boundary(console, snapshot_id):
            yield
        return

    command = active_review_command(console, snapshot_id)
    if command is not None:
        # Preparation is I/O-free. An already active command uses a savepoint
        # on its own connection and the same review-event buffer.
        transaction = nullcontext() if command.preparing else workflow_transaction(console.workflow_review_store)
        with command.savepoint(), transaction, buffer_events(console._ledger_path):
            yield
        return

    # Empty submissions and callers already inside a store command still use
    # the native document transaction. Refresh only disposable state afterward.
    with console._store_write_lock():
        try:
            with _document_batch_transaction(console, snapshot_id), buffer_events(console._ledger_path):
                yield
        finally:
            try:
                console._refresh_review_runtime()
                console._bindings_baseline = deepcopy(console._bindings)
            except Exception:
                logging.getLogger(__name__).warning("heading_batch_review_refresh_failed")


@contextmanager
def _document_batch_transaction(console, snapshot_id: str) -> Iterator[None]:
    """The document fallback takes authorization before the document row."""
    console._require_review_store_configured()
    with console._store_write_lock():
        bind_workflow_stores(
            console.workflow_document_store,
            console.workflow_identity_store,
            getattr(console, "workflow_review_store", None),
        )
        try:
            with _working_revision(console, snapshot_id), workflow_transaction(
                console.workflow_document_store,
            ) as connection:
                review_store = getattr(console, "workflow_review_store", None)
                if review_store is not None:
                    # Ordinary review writes take this lock before the document row.
                    review_store._lock_authorizations(connection)
                row = connection.execute(
                    "SELECT snapshot_id FROM workflow.documents WHERE snapshot_id=%s FOR UPDATE",
                    (snapshot_id,),
                ).fetchone()
                if row is None:
                    raise ConsoleError("unknown_snapshot")
                console._reload_store_locked()
                console._require_mutable_working_revision(snapshot_id)
                yield
        finally:
            # The native transaction has completed or rolled back. Refresh
            # disposable state without changing its outcome or original error.
            try:
                console._reload_store_locked()
                console.refresh_objects_expected_revision(snapshot_id)
            except Exception:
                logging.getLogger(__name__).warning("heading_batch_document_refresh_failed")


@contextmanager
def _working_revision(console, snapshot_id: str) -> Iterator[None]:
    """Hold the writer lock and restore the caller's batch marker."""
    with console._store_write_lock():
        console._reload_store_locked()
        console._require_mutable_working_revision(snapshot_id)
        previous = getattr(console._objects_tls, "heading_batch_snapshot", None)
        console._objects_tls.heading_batch_snapshot = snapshot_id
        try:
            yield
        finally:
            console._objects_tls.heading_batch_snapshot = previous
            console._objects_expected_revs().pop(snapshot_id, None)
