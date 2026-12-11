"""Transaction boundary for reprocessing and source recovery."""
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from src.console_error import ConsoleError
from src.review.review_command_state_v1 import active_review_command
from src.workflows.workflow_transaction_v1 import workflow_transaction


@contextmanager
def reprocessing_transaction(console, snapshot_id: str) -> Iterator[None]:
    """Use the existing command that owns the document's reprocessing state."""
    if getattr(type(console), "_metis_workflow_review_authority", False):
        command = active_review_command(console, snapshot_id)
        if command is not None and command.preparing:
            with command.savepoint():
                yield
            return

        console._require_review_store_configured()
        if not console._store_command_applies():
            # A raw transaction cannot recover reprocessing without a command owner.
            raise ConsoleError("reprocessing_store_command_required")
        with console._store_command(snapshot_id, lock_row=True, buffered=False):
            yield
        return

    if hasattr(console, "workflow_document_store"):
        with _document_reprocessing_transaction(console, snapshot_id):
            yield
        return

    # Compatibility for the local single-worker console.
    with console._store_write_lock():
        console._reload_store_locked()
        console._processing_command_envelope(snapshot_id)
        yield


@contextmanager
def _document_reprocessing_transaction(console, snapshot_id: str) -> Iterator[None]:
    """Keep the document-only boundary fail-closed without review storage."""
    console._require_review_store_configured()
    with console._store_write_lock(), workflow_transaction(console.workflow_document_store) as connection:
        connection.execute("SELECT set_config('metis.document_storage_writer','v1',true)")
        console.workflow_review_store._lock_authorizations(connection)
        row = connection.execute(
            "SELECT snapshot_id FROM workflow.documents WHERE snapshot_id=%s FOR UPDATE",
            (snapshot_id,),
        ).fetchone()
        if row is None:
            raise ConsoleError("unknown_snapshot")
        console._reload_store_locked()
        yield
