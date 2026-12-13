"""Document reclassification, full review and audit within the existing transaction."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from src.console_error import ConsoleError
from src.review.review_command_state_v1 import review_bindings_view, review_envelopes_view
from src.review.review_ledger import append_event
from src.review.revision_workflow import current_revisions
from src.review.beslisboom_path_v1 import CLOSED_KLASSEN, review_path_for_klasse

DOCUMENT_CLASS_CHANGED_EVENT = "document_class_changed"
RICHTLIJN_PATH_KLASSEN = frozenset(CLOSED_KLASSEN) - {"beslisboom"}


def review_model_for_klasse(klasse: str) -> str:
    return review_path_for_klasse(klasse)


def is_cross_model_class_change(from_class: str, to_class: str) -> bool:
    return review_model_for_klasse(from_class) != review_model_for_klasse(to_class)


def class_change_consequence(from_class: str, to_class: str) -> dict[str, Any]:
    cross = is_cross_model_class_change(from_class, to_class)
    return {
        "source_unchanged": True,
        "model": "cross_model" if cross else "same_model",
        "objects": "successor_required" if cross else "kept",
        "review": "full_re_review",
        "direct_change_allowed": not cross,
        "from_class": from_class,
        "to_class": to_class,
    }


def source_identity_fields(envelope: dict[str, Any]) -> dict[str, Any]:
    return {
        "sha256": envelope.get("sha256"),
        "title": envelope.get("title"),
        "version": envelope.get("version"),
        "locator": envelope.get("locator"),
        "source_id": envelope.get("source_id"),
        "live_url": envelope.get("live_url"),
        "immutable_storage_locator": envelope.get("immutable_storage_locator"),
        "binary_path": envelope.get("binary_path"),
        "date": envelope.get("date"),
    }


def _require_full_review(rows: list[dict[str, Any]]) -> None:
    for row in current_revisions(rows):
        governance = row.setdefault("governance", {})
        governance["validation_status"] = "needs_review"
        governance["validated_by"] = None
        governance["validation_date"] = None
        governance["review_snapshot_hash"] = None


def _record_class_change(ledger_path, account, envelope, from_class):
    append_event(
        ledger_path,
        event_type=DOCUMENT_CLASS_CHANGED_EVENT,
        object_id=envelope["snapshot_id"],
        object_version=str(envelope.get("version") or ""),
        actor=account["username"],
        details={
            "snapshot_id": envelope["snapshot_id"],
            "sha256": envelope["sha256"],
            "title": envelope["title"],
            "from_class": from_class,
            "to_class": envelope["class"],
            "actor_id": account["account_id"],
            "display_name": account["display_name"],
            "model": "same_model",
        },
    )


def promote_class(
    self,
    *,
    actor_id: str,
    snapshot_id: str,
    new_class: str,
) -> dict[str, Any]:
    account = self._require_role(actor_id, "reviewer")
    if new_class not in CLOSED_KLASSEN:
        raise ConsoleError("invalid_class")
    live = self._envelope(snapshot_id)
    if self.snapshot_is_published(snapshot_id):
        raise ConsoleError("published_class_change_blocked")
    from_class = live["class"]
    if new_class == from_class:
        raise ConsoleError("class_unchanged")
    if is_cross_model_class_change(from_class, new_class):
        # Re-forming the source for another model is new formation work. It
        # never rewrites this WorkingRevision in place (T11): it is created as
        # an explicit successor (create_review_successor with class_).
        raise ConsoleError("decision_graph_class_change_requires_successor" if live.get("decision_graph")
                           else "knowledge_class_change_requires_successor")
    identity_before = source_identity_fields(live)
    original_rows, expected_revision = self.snapshot_objects_and_revision(snapshot_id, include_blocked=True)
    self._verified_source_bytes(live)
    envelope = deepcopy(live)
    new_envelopes = deepcopy(review_envelopes_view(self))
    new_bindings = deepcopy(review_bindings_view(self))
    rows = deepcopy(original_rows)
    envelope["class"] = new_class
    _require_full_review(rows)
    new_envelopes[snapshot_id] = envelope
    new_bindings[snapshot_id] = [{**row, "valid": False} for row in new_bindings.get(snapshot_id, [])]
    with self._store_write_lock():
        self._reload_store_locked()
        self._require_role(actor_id, "reviewer")
        self._assert_source_work_unchanged(live, expected_revision, "published_class_change_blocked")
        self._commit_prepared_store(
            objects=(snapshot_id, rows),
            envelopes=new_envelopes,
            bindings=new_bindings,
            expected_revision=expected_revision,
            ledger_fn=lambda: _record_class_change(self._ledger_path, account, envelope, from_class),
        )
    receipt = self._receipt(envelope)
    if source_identity_fields(receipt) != identity_before:
        raise ConsoleError("source_identity_must_not_change")
    return receipt
