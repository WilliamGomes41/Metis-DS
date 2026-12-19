"""Confirm the type of one eligible object in its current working revision."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from src.console_error import ConsoleError
from src.integrity_kernel import stamp_canonical_hashes
from src.publication.publish_authorization_v1 import invalidate_for_object
from src.review import ko_transitions_v1
from src.review.beslisboom_path_v1 import is_confirmable_type_for_path, review_path_for_klasse
from src.review.four_eyes_rules_v1 import mark_four_eyes_on_object
from src.review.knowledge_path_v1 import content_reviewable, is_knowledge_object
from src.review.review_command_state_v1 import review_bindings_view
from src.review.revision_workflow import bump_patch, with_current_revision
from src.vorming.admission_gate_v1 import is_admission_blocked
from src.vorming.recommendation_semantics_v1 import CONFIRMED_FIELD


def confirm_object_type(
    self,
    *,
    actor_id: str,
    snapshot_id: str,
    object_id: str,
    confirmed_object_type: str,
    expected_revision: str | None = None,
) -> dict[str, Any]:
    reviewer = self._require_role(actor_id, "reviewer")
    self._require_mutable_working_revision(snapshot_id)
    if actor_id not in self._envelope(snapshot_id)["named_reviewers"]:
        raise ConsoleError("reviewer_not_named_on_snapshot")
    review_path = review_path_for_klasse(self._envelope(snapshot_id)["class"])
    if not is_confirmable_type_for_path(confirmed_object_type, review_path):
        raise ConsoleError("unknown_object_type")
    current = self.snapshot_objects(snapshot_id, for_update=True)
    target = next((row for row in current if row["object_id"] == object_id), None)
    if target is None:
        raise ConsoleError("unknown_object")
    previous = deepcopy(target)
    if target.get("object_type") == "document":
        raise ConsoleError("unknown_object_type")
    # Reclassifying a heading or typing source context grants no review authority.
    # An ordinary candidate must pass Admission first. Correction reruns it separately.
    if is_admission_blocked(target, review_path=review_path) or (
        review_path != "boom" and is_knowledge_object(target, review_path) and not content_reviewable(target)
    ):
        raise ConsoleError("blocked_candidate_not_reviewable")
    self._require_open_original(snapshot_id, object_id)
    if target.get("confirmed_object_type") != confirmed_object_type:
        target["object_version"] = bump_patch(str(target.get("object_version") or "1.0"))
    target["confirmed_object_type"] = confirmed_object_type
    target["object_type"] = confirmed_object_type
    if confirmed_object_type not in {"recommendation", "outcome"}:
        target.pop("confirmed_recommendation_strength", None)
    if confirmed_object_type != "recommendation":
        target.pop(CONFIRMED_FIELD, None)
    mark_four_eyes_on_object(target, confirmed_type=confirmed_object_type)
    target = self._prepare_knowledge_revision(snapshot_id, previous, target,
        reason="type confirmation", actor=reviewer["username"])
    stamp_canonical_hashes(target)
    history = with_current_revision(self._load_objects(snapshot_id), target)
    new_bindings = deepcopy(review_bindings_view(self))
    new_bindings[snapshot_id] = invalidate_for_object(new_bindings.get(snapshot_id, []), object_id)
    ko_transitions_v1.apply_ko_event(current=previous, prepared=target, event='confirm_type',
        review_path=review_path, after_bindings=new_bindings.get(snapshot_id, []))
    self._commit_prepared_store(
        objects=(snapshot_id, history),
        bindings=new_bindings,
        expected_revision=expected_revision,
    )
    return deepcopy(target)
