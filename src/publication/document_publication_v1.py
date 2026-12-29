"""Document publication and the decision-tree confirmation shared with the UI."""
from __future__ import annotations

from typing import Any

from src.console_error import ConsoleError
from src.integrity_kernel import stable_hash
from src.workflows.workflow_transaction_v1 import workflow_transaction


def document_release_confirmation(console, snapshot_id: str) -> str | None:
    """Bind the form to the displayed graph, including compact document inputs."""
    header = console._envelope(snapshot_id)
    if not header.get("decision_graph"):
        return None
    if "_document_inputs" in header:
        header = console._tree_envelope(snapshot_id, envelope=header)
    return _confirmation(console, snapshot_id, header)


def _confirmation(console, snapshot_id: str, envelope: dict[str, Any]) -> str:
    return stable_hash({
        "snapshot_id": snapshot_id,
        "working_revision_id": envelope.get("working_revision_id"),
        "objects_revision": console.objects_revision(snapshot_id),
        "graph": envelope.get("decision_graph"),
        "graph_reviews": envelope.get("decision_graph_reviews"),
        "review_policy": envelope.get("review_policy"),
    })


def _prepare_tree(console, snapshot_id, header):
    if (header.get("decision_graph") and "_document_inputs" in header
            and not console.snapshot_is_published(snapshot_id)):
        try:
            return console._tree_envelope(snapshot_id, envelope=header)
        except (AttributeError, ConsoleError):
            # The locked readiness check owns the refusal and its audit record.
            return None
    return None


def publish_document(
    console, *, actor_id: str, snapshot_id: str, expected_document_revision: str | None,
) -> dict[str, Any]:
    """Serialize with context review, including when reconciling a committed release."""
    console._require_role(actor_id, "publisher")
    tree_input = None
    if not getattr(console, "object_release_sources", None):
        tree_input = _prepare_tree(console, snapshot_id, console._envelope(snapshot_id))

    with console._store_write_lock():
        with workflow_transaction(console.workflow_review_store) as connection:
            console._lock_document_row(connection, snapshot_id)
            console._reload_store_locked()
            if getattr(console, "object_release_sources", None):
                header = console._envelope(snapshot_id)
                if header.get("class") != "beslisboom" or not header.get("decision_graph"):
                    raise ConsoleError("object_publication_required")
                tree_input = _prepare_tree(console, snapshot_id, header)
                current = tree_input if tree_input is not None else header
                if expected_document_revision != _confirmation(console, snapshot_id, current):
                    raise ConsoleError("document_release_selection_changed")

            # The canonical commit is independent of this workflow transaction.
            # Durable reconciles an existing release before attempting a new one.
            return console._publish_locked(
                actor_id=actor_id, snapshot_id=snapshot_id, tree_input=tree_input,
            )
