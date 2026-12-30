"""Prepare and commit one source-bound correction through the existing Review stores."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from src.console_error import ConsoleError, SNAPSHOT_OBJECT_WRITE_CONFLICT
from src.publication.publish_authorization_v1 import invalidate_for_object
from src.review.beslisboom_path_v1 import review_path_for_klasse
from src.review.correction_preparation_v1 import has_legacy_unit_evidence, prepare_correction
from src.review import ko_transitions_v1
from src.review.review_cockpit_v1 import broncontext_parts
from src.review.review_command_state_v1 import review_bindings_view, review_envelopes_view
from src.review.review_ledger import append_event
from src.settings.quality_evidence_v1 import review_evidence
from src.workflows.processing_archives_v1 import TREE_FIELDS


def _norm(value: str) -> str:
    return " ".join(str(value or "").split())


def _source_context(obj: dict[str, Any]) -> str:
    parts = broncontext_parts(obj)
    return _norm(
        " ".join(
            str(parts.get(key) or "")
            for key in ("previous_paragraph", "source_text_exact", "next_paragraph")
        )
    )


def validate_source_bound_patch(
    self,
    *,
    snapshot_id: str,
    object_id: str,
    patch: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    current = self._current_object(snapshot_id, object_id)
    candidates: list[str] = []
    for op in patch.get("operations") or []:
        if op.get("op") != "set" or op.get("path") != "content.clean_text":
            continue
        candidate = _norm(str(op.get("value") or ""))
        if not candidate or candidate not in _source_context(current):
            raise ConsoleError("correction_not_source_bound")
        candidates.append(candidate)
    return current, candidates


def correct_source_bound_object(self, **kwargs: Any) -> dict[str, Any]:
    """Neutralize the legacy auto-apply call; explicit repair bypasses this."""
    snapshot_id = str(kwargs.get("snapshot_id") or "")
    self._require_mutable_working_revision(snapshot_id)
    object_id = str(kwargs.get("object_id") or "")
    patch = kwargs.get("patch") or {}
    current = self._current_object(snapshot_id, object_id)
    operations = list(patch.get("operations") or [])
    signal = self._latest_review_signal(object_id, decision="revise")
    proposed = _norm(
        str(((signal or {}).get("details") or {}).get("proposed_correction") or "")
    )
    if (
        proposed
        and (current.get("governance") or {}).get("validation_status") == "revise"
        and len(operations) == 1
        and operations[0].get("op") == "set"
        and operations[0].get("path") == "content.clean_text"
        and _norm(str(operations[0].get("value") or "")) == proposed
    ):
        return deepcopy(current)
    if not (review_path_for_klasse(self._envelope(snapshot_id)["class"]) == "boom"
            and has_legacy_unit_evidence(current)):
        self._validate_source_bound_patch(
            snapshot_id=snapshot_id, object_id=object_id, patch=patch
        )
    # The kernel rejects retired units independently of the visible text.
    return self._correct_object_revision(**kwargs)


def _correction_account(console, actor_id):
    account = console._account(actor_id)
    if "researcher" not in account["roles"] and "reviewer" not in account["roles"]:
        raise ConsoleError("correction_role_required")
    return account


def _require_assignment(console, account, actor_id, snapshot_id):
    if "researcher" not in account["roles"] and actor_id not in console._envelope(snapshot_id)["named_reviewers"]:
        raise ConsoleError("reviewer_not_named_on_snapshot")


def _recheck_before_commit(console, envelope, snapshot_id, revision, fragments, actor_id):
    """Repeat the mutable checks under the write lock against freshly loaded state."""
    console._reload_store_locked()
    console._assert_source_work_unchanged(envelope, revision, "published_working_revision_immutable")
    console._require_mutable_working_revision(snapshot_id)
    if review_path_for_klasse(envelope["class"]) != "boom":
        pinned_path, _ = console._verified_source_bytes(envelope)
        if console._read_source_fragments(envelope, pinned_path) != fragments:
            raise ConsoleError(SNAPSHOT_OBJECT_WRITE_CONFLICT, current_revision=console.objects_revision(snapshot_id))
    account = _correction_account(console, actor_id)
    _require_assignment(console, account, actor_id, snapshot_id)


def correct_object(
    self,
    *,
    actor_id: str,
    snapshot_id: str,
    object_id: str,
    patch: dict[str, Any],
    additional_source_fragments: list[dict[str, Any]] | None = None,
    materialisation_decision: dict[str, Any] | None = None,
    source_repair_spec: dict[str, Any] | None = None,
    rereview_scope: str = "document",
    expected_revision: str | None = None,
) -> dict[str, Any]:
    """Bind the prepared revision, invalidations and both audit events to one commit."""
    account = _correction_account(self, actor_id)
    if rereview_scope not in {"document", "object"}:
        raise ConsoleError("unknown_rereview_scope")
    if self.snapshot_is_published(snapshot_id):
        raise ConsoleError("published_working_revision_immutable")
    _require_assignment(self, account, actor_id, snapshot_id)
    current, revision = self.snapshot_objects_and_revision(snapshot_id)
    if expected_revision is not None and expected_revision != revision:
        raise ConsoleError(SNAPSHOT_OBJECT_WRITE_CONFLICT, current_revision=revision)
    target = next((row for row in current if row["object_id"] == object_id), None)
    if target is None:
        raise ConsoleError("unknown_object")

    revised, envelope, fragments = prepare_correction(
        self, account=account, snapshot_id=snapshot_id, target=target, current=current, patch=patch,
        additional_source_fragments=additional_source_fragments,
        materialisation_decision=materialisation_decision, source_repair_spec=source_repair_spec,
    )
    history = self._load_objects(snapshot_id)
    history.append(revised)
    new_envelopes: dict[str, Any] | None = None
    if rereview_scope == "document":
        new_envelopes = deepcopy(review_envelopes_view(self))
        new_envelope = deepcopy(envelope)
        if '_document_inputs' in new_envelope:
            new_envelope = {k: v for k, v in new_envelope.items() if k not in TREE_FIELDS}
        new_envelopes[snapshot_id] = new_envelope
    new_bindings = deepcopy(review_bindings_view(self))
    new_bindings[snapshot_id] = invalidate_for_object(new_bindings.get(snapshot_id, []), object_id)
    audit_envelope = envelope
    if '_document_inputs' in envelope and 'quality_processing_runs' not in envelope:
        runs = self.workflow_document_store.review_command_quality_input(snapshot_id, [object_id], envelope=envelope)
        audit_envelope = {**envelope, 'quality_processing_runs': runs}

    def record_correction():
        append_event(self._ledger_path, event_type="revision_created", object_id=object_id,
                     object_version=revised["object_version"], actor=account["username"],
                     details={"previous_object_version": target["object_version"],
                              "revision_patch_hash": revised["provenance"]["revision_patch_hash"],
                              "reason": patch["reason"]})
        append_event(self._ledger_path, event_type="quality_object_corrected", object_id=object_id,
                     object_version=revised["object_version"], actor=account["username"],
                     details={"snapshot_id": snapshot_id,
                              "quality_evidence": review_evidence(audit_envelope, target, revised)})

    with self._store_write_lock():
        try:
            with self._reprocessing_transaction(snapshot_id):
                _recheck_before_commit(self, envelope, snapshot_id, revision, fragments, actor_id)
                ko_transitions_v1.apply_ko_event(
                    current=target, prepared=revised, event="correct",
                    review_path=review_path_for_klasse(envelope["class"]),
                    after_bindings=new_bindings.get(snapshot_id, []),
                )
                self._commit_prepared_store(
                    objects=(snapshot_id, history),
                    envelopes=new_envelopes,
                    bindings=new_bindings,
                    snapshot_id=snapshot_id,
                    expected_revision=revision,
                    ledger_fn=record_correction,
                )
        except Exception:
            self._recover_after_failed_correction()
            raise
    return deepcopy(revised)
