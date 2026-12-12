"""Final closure hardening for deterministic Review repair.

Routes structured repairs to the existing writer after checking that the
working revision is mutable. Ordinary review never receives repair authority.
"""
from __future__ import annotations

from typing import Any

from src.review.deterministic_review_repair_v1 import (
    REPAIR_CLASSIFICATION,
    REPAIR_MERGE_OBJECTS,
    REPAIR_SOURCE_UNITS,
    REPAIR_SUPPORT_RELATION,
    DeterministicRepairReviewConsole,
)
from src.publication.publication_readiness_v1 import PublicationReadinessMixin

PUBLISHED_WORKING_REVISION_IMMUTABLE = "published_working_revision_immutable"


class ReviewClosureConsole(PublicationReadinessMixin, DeterministicRepairReviewConsole):
    """Route review and repair through their existing transaction owners."""

    def review_object(self, *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        from src.review.review_command_state_v1 import active_review_command
        from src.workflows.store_command_v1 import owned_store_command
        if (not args and getattr(self, '_metis_workflow_review_authority', False)
                and active_review_command(self) is None
                and owned_store_command(self) is None
                and not getattr(self._objects_tls, 'heading_batch_snapshot', None)):
            from src.review.review_command_v1 import execute_review_command
            return execute_review_command(
                self, kwargs, lambda command: self._apply_review_submission(**command),
            )
        return self._apply_review_submission(*args, **kwargs)

    def _apply_review_submission(self, *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        snapshot_id = str(kwargs.get("snapshot_id") or "")
        self._require_mutable_working_revision(snapshot_id)
        return self._review_with_repair_gate(*args, **kwargs)

    def correct_object(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        snapshot_id = str(kwargs.get("snapshot_id") or "")
        self._require_mutable_working_revision(snapshot_id)
        return self._correct_source_bound_object(*args, **kwargs)

    def repair_kind_for_submission(self, submission: dict[str, Any]) -> str:
        suitability = str(submission.get("suitability") or "")
        if suitability == "samenvoegen":
            return REPAIR_MERGE_OBJECTS
        if suitability == "alleen_onderbouwing":
            return REPAIR_SUPPORT_RELATION
        if suitability != "ja":
            return REPAIR_SOURCE_UNITS

        snapshot_id = str(submission.get("snapshot_id") or "")
        object_id = str(submission.get("object_id") or "")
        current = self._current_object(snapshot_id, object_id)
        current_type = str(
            current.get("confirmed_object_type")
            or current.get("object_type")
            or ""
        )
        requested_type = str(submission.get("confirmed_object_type") or "")
        type_change = (
            submission.get("type_action") == "type_wijzigen"
            and bool(requested_type)
            and requested_type != current_type
        )

        requested_parent = str(submission.get("parent_choice") or "")
        current_parent = str(current.get("parent_object_id") or "")
        position_change = (
            submission.get("documentpositie_action") == "andere_kop"
            and bool(requested_parent)
            and requested_parent != current_parent
        )

        requested_strength = str(submission.get("recommendation_strength") or "")
        current_strength = str(current.get("confirmed_recommendation_strength") or "")
        strength_change = bool(requested_strength) and requested_strength != current_strength

        if type_change or position_change or strength_change:
            return REPAIR_CLASSIFICATION
        return REPAIR_SOURCE_UNITS

    def _source_repair_provenance_patch(self, repair_spec: dict[str, Any]) -> dict[str, Any]:
        """Keep the revision engine's patch hash and its revision_created evidence."""
        return {}

    def submit_review_resolution(self, **kwargs: Any) -> dict[str, Any]:
        from src.review.review_command_state_v1 import active_review_command
        from src.workflows.store_command_v1 import owned_store_command
        if (kwargs.get('repair_kind') == REPAIR_SOURCE_UNITS
                and kwargs.get('expected_revision')
                and getattr(self, '_metis_workflow_review_authority', False)
                and active_review_command(self) is None
                and owned_store_command(self) is None):
            from src.review.review_command_v1 import execute_source_resolution
            return execute_source_resolution(self, kwargs, self._submit_review_resolution)
        return self._submit_review_resolution(**kwargs)

    def _submit_review_resolution(self, **kwargs: Any) -> dict[str, Any]:
        snapshot_id = str(kwargs.get("snapshot_id") or "")
        self._require_mutable_working_revision(snapshot_id)
        return DeterministicRepairReviewConsole.submit_review_resolution(self, **kwargs)
