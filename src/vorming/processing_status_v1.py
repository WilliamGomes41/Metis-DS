"""Detail status for a single source, including retry and resume eligibility."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from src.console_error import ConsoleError
from src.vorming.bounded_formation_v1 import formation_progress as project_formation_progress
from src.vorming.processing_retry_v1 import status
from src.vorming.recoverable_formation_v1 import incomplete
from src.vorming.source_extraction_record_v1 import stored_extraction
from src.vorming.source_selection_authorization_v1 import authorize
from src.vorming.source_selection_v1 import resume_contract_current


def processing_status(self, snapshot_id: str, *, task_store, actor_id: str | None = None,
                      formation_fragments=None) -> dict[str, Any]:
    """Actuele detailcontrole; compacte overzichten gebruiken eigen expliciete invoer."""
    envelope = self._processing_envelope(snapshot_id)
    if actor_id is not None:
        authorize(self, actor_id, envelope)
    result = status(envelope, policy=self._processing_limits())
    if (self.snapshot_is_published(snapshot_id)
            or self._read_current_objects(snapshot_id)
            or self.object_review_bindings(snapshot_id, objects=self._read_current_objects(snapshot_id))):
        result["retry_allowed"] = False
    stored_incomplete = incomplete(envelope)
    if not stored_incomplete:
        # Zonder opgeslagen open vorming is de diepe controle identiek
        # (``incomplete`` eindigt dan direct op False).
        result["formation_incomplete"] = stored_incomplete
        result["formation_checked"] = not stored_incomplete
    else:
        objects = self._read_current_objects(snapshot_id)
        if formation_fragments is None:
            try:
                formation_fragments = self._prepared_review_source(envelope)
                if formation_fragments is None:
                    formation_fragments = stored_extraction(envelope)
            except ConsoleError:
                formation_fragments = None
        result["formation_incomplete"] = incomplete(envelope, objects=objects,
            bindings=self.object_review_bindings(snapshot_id, objects=objects),
            fragments=formation_fragments)
        result["formation_checked"] = True
    evidence = (envelope.get("semantic_replay") or {}).get("provider_evidence") or {}
    result["formation_state"] = "pending" if result["formation_incomplete"] else "complete"
    if evidence.get("task_policy"):
        result["formation_progress"] = deepcopy(
            evidence.get("formation_progress") or project_formation_progress(evidence)
        )
    else:
        result["formation_progress"] = {}
    if envelope.get("processing_storage") == "task-v1":
        latest = next(reversed(envelope.get("processing_attempts") or []), {})
        reference = (latest.get("diagnostic") or {}).get("validator_input_ref")
        if reference:
            result["formation_progress"] = task_store(self.workflow_document_store).progress(reference["context_id"], attempt=latest)
            # A successful activation can contain independent review work
            # and unresolved source findings. Attempt success is not closure.
            activated = bool(envelope.get("semantic_replay")) and latest.get("state") in {"succeeded", "incomplete_budget"}
            result["formation_incomplete"] = result["formation_incomplete"] or not activated
            result["formation_state"] = "pending" if result["formation_incomplete"] else "complete"
            result["formation_checked"] = bool(envelope.get("semantic_replay")) or not result["formation_incomplete"]
    result["resume_allowed"] = bool(self._can_resume_formation(snapshot_id, envelope=envelope)
        and resume_contract_current(envelope) and result["state"] != "running"
        and (result["retry_attempts_used"] < result["max_attempts"] or result["recovery_available"])
        and result["reason_code"] not in {"processing_retry_cooldown", "processing_structural_limit"})
    return result
