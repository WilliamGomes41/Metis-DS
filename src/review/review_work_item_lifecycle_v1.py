"""Read cached lifecycle status for a Review work item with the existing fallback."""
from __future__ import annotations

from src.documents.document_status_ui_v1 import current_document_lifecycle_status
from src.operations_console_v1 import OperationsConsole


def _fallback_lifecycle_status() -> dict[str, str]:
    return {
        "workflow_status": "processing",
        "release_status": "none",
        "serving_status": "inactive",
        "presentation_status": "processing",
    }


def _lifecycle_for_work_item(
    console: OperationsConsole,
    snapshot_id: str,
) -> dict[str, str]:
    cached = current_document_lifecycle_status(snapshot_id)
    if cached is not None:
        return cached
    try:
        return dict(console.document_lifecycle_status(snapshot_id))  # type: ignore[attr-defined]
    except AttributeError:
        return _fallback_lifecycle_status()
