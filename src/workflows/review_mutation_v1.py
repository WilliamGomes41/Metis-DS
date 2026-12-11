"""Explicit transaction boundary for Review mutations."""
from __future__ import annotations

from contextlib import contextmanager, nullcontext
from copy import deepcopy
from typing import Iterator

from src.console_error import ConsoleError, SNAPSHOT_OBJECT_WRITE_CONFLICT
from src.review.review_command_state_v1 import active_review_command
from src.review.review_ledger import buffer_events
from src.workflows.workflow_transaction_v1 import workflow_transaction


@contextmanager
def atomic_snapshot_mutation(console, snapshot_id: str) -> Iterator[None]:
    """Apply a mutation within the existing PostgreSQL owner's boundary."""
    console._require_review_authority()
    command = active_review_command(console, snapshot_id)
    if command is not None:
        transaction = nullcontext() if command.preparing else workflow_transaction(console.workflow_review_store)
        with command.savepoint(), transaction, buffer_events(console._ledger_path):
            yield
        return

    if getattr(console._objects_tls, "heading_batch_snapshot", None) == snapshot_id:
        # The heading batch already owns the transaction and audit buffer.
        yield
        return

    console._require_review_store_configured()
    if console._store_command_applies():
        with console._store_command(snapshot_id):
            yield
        return

    # Legacy callers can already own a raw PostgreSQL transaction. Restore
    # only disposable state if the nested mutation fails.
    try:
        with console._store_write_lock():
            console._reload_store_locked()
            with workflow_transaction(console.workflow_review_store), buffer_events(console._ledger_path):
                yield
    except Exception as exc:
        if isinstance(exc, ConsoleError) and exc.code == SNAPSHOT_OBJECT_WRITE_CONFLICT:
            with console._store_write_lock():
                console.refresh_workflow_documents()
                console.refresh_objects_expected_revision(snapshot_id)
                console._refresh_review_runtime()
                console._bindings_baseline = deepcopy(console._bindings)
            raise
        console._refresh_after_rollback(snapshot_id, exc)
        raise
