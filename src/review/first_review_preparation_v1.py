"""Prepare the type, recommendation and relations of one detached review object."""
from __future__ import annotations

from typing import Any

from src import utc_clock
from src.console_error import ConsoleError
from src.integrity_kernel import stamp_canonical_hashes
from src.knowledge_relations_v1 import (
    CONFIRMED_FIELD as CONFIRMED_KNOWLEDGE_RELATIONS_FIELD,
    PROPOSED_FIELD as PROPOSED_KNOWLEDGE_RELATIONS_FIELD,
    STRUCTURAL_RELATION_TYPES,
    confirmed_knowledge_relations_of,
)
from src.object_taxonomy_v1 import is_closed_recommendation_strength
from src.review.beslisboom_path_v1 import (
    is_confirmable_type_for_path,
    is_geen_actie_outcome,
    map_geen_actie,
    outcome_review_errors,
)
from src.review.four_eyes_v1 import mark_four_eyes_on_object
from src.review.knowledge_relation_review_v1 import (
    build_confirmed_relation_set,
    legacy_confirmed_mirror,
    relation_review_evidence,
)
from src.review.revision_workflow import bump_patch
from src.vorming.recommendation_semantics_v1 import (
    CONFIRMED_FIELD as CONFIRMED_RECOMMENDATION_SEMANTICS_FIELD,
    LEGACY_CONFIRMED_FIELD as LEGACY_CONFIRMED_RECOMMENDATION_STRENGTH_FIELD,
    confirmed_recommendation_semantics_from_review,
    confirmed_recommendation_semantics_of,
    proposed_recommendation_semantics_of,
    resolve_annotation_recommendation_review,
)


def _resolve_semantics(target, direction_choice, strength_level_choice):
    existing_semantics = confirmed_recommendation_semantics_of(target)
    effective_direction = direction_choice or str(existing_semantics.get("direction") or "")
    if strength_level_choice:
        effective_strength_level = strength_level_choice
    elif existing_semantics.get("strength_status") == "not_stated":
        effective_strength_level = "not_stated"
    else:
        effective_strength_level = str(existing_semantics.get("strength") or "")
    try:
        return confirmed_recommendation_semantics_from_review(
            target,
            direction=effective_direction,
            strength_choice=effective_strength_level,
        )
    except ValueError as exc:
        raise ConsoleError(str(exc)) from exc


def validate_review_choices(target, *, decision, review_path, apply_type, confirmed,
                            recommendation_strength, recommendation_direction, recommendation_strength_level,
                            recommendation_review_action, recommendation_proposal_token):
    """Validate against the original before any relation or type changes."""
    review_confirmation = recommendation_review = None
    stamp_type = confirmed or target.get("confirmed_object_type") or target.get("object_type")
    strength_preview = (recommendation_strength or "").strip() or None
    direction_preview = (recommendation_direction or "").strip() or None
    strength_level_preview = (recommendation_strength_level or "").strip() or None
    has_new_recommendation_semantics = bool(
        proposed_recommendation_semantics_of(target)
        or confirmed_recommendation_semantics_of(target)
        or direction_preview
        or strength_level_preview
    )
    new_recommendation_semantics_mode = (
        review_path != "boom"
        and stamp_type == "recommendation"
        and has_new_recommendation_semantics
    )
    optional_review = (decision == "approve" and review_path != "boom"
                       and stamp_type == "recommendation"
                       and bool((target.get("metadata") or {}).get("human_annotation")))
    if recommendation_review_action is not None and not optional_review:
        raise ConsoleError("recommendation_review_choice_invalid")
    if optional_review:
        action = recommendation_review_action
        if action is None and (direction_preview or strength_level_preview):
            # Direct kernel callers may explicitly provide a pair.
            action = "decline"
        if strength_preview:
            raise ConsoleError("legacy_recommendation_strength_not_allowed")
        try:
            review_confirmation, recommendation_review = resolve_annotation_recommendation_review(
                target, action=action, token=recommendation_proposal_token,
                direction=direction_preview, strength=strength_level_preview)
        except ValueError as exc:
            raise ConsoleError(str(exc)) from exc
    elif decision == "approve" and new_recommendation_semantics_mode:
        _resolve_semantics(target, direction_preview, strength_level_preview)
        if strength_preview:
            raise ConsoleError("legacy_recommendation_strength_not_allowed")
    if decision == "approve" and stamp_type == "outcome":
        effective = strength_preview or target.get("confirmed_recommendation_strength")
        if not effective and not is_geen_actie_outcome(
            str((target.get("content") or {}).get("clean_text") or "")
        ):
            raise ConsoleError("outcome_strength_required")
    if strength_preview:
        legacy_strength_allowed = (
            stamp_type == "outcome"
            or (stamp_type == "recommendation" and not new_recommendation_semantics_mode)
        )
        if legacy_strength_allowed:
            if not is_closed_recommendation_strength(strength_preview):
                raise ConsoleError("unknown_recommendation_strength")
        else:
            will_clear = apply_type and confirmed and target.get(
                "confirmed_recommendation_strength"
            )
            if not will_clear:
                raise ConsoleError("recommendation_strength_requires_recommendation")
    return review_confirmation, recommendation_review


def prepare_review_type(target, *, current, review_semantics_base_version, decision, review_path, apply_type, confirmed,
                        recommendation_review, review_confirmation, recommendation_strength,
                        recommendation_direction, recommendation_strength_level):
    """Update only the detached working copy, before resolving relation versions."""
    if apply_type and confirmed:
        if not is_confirmable_type_for_path(confirmed, review_path):
            raise ConsoleError("unknown_object_type")
        if target.get("object_type") != "document":
            if target.get("confirmed_object_type") != confirmed:
                target["object_version"] = bump_patch(str(target.get("object_version") or "1.0"))
            target["confirmed_object_type"] = confirmed
            target["object_type"] = confirmed
            if confirmed != "recommendation":
                target.pop(CONFIRMED_RECOMMENDATION_SEMANTICS_FIELD, None)
            mark_four_eyes_on_object(target, confirmed_type=confirmed)
            stamp_canonical_hashes(target)
    if decision == "approve" and confirmed == "outcome":
        errors = outcome_review_errors(target, peers=current)
        if errors:
            raise ConsoleError("outcome_review_failed", ",".join(errors))
    strength = (recommendation_strength or "").strip() or None
    stamp_type = confirmed or target.get("confirmed_object_type") or target.get("object_type")
    direction_choice = (recommendation_direction or "").strip()
    strength_level_choice = (recommendation_strength_level or "").strip()
    has_new_recommendation_semantics = bool(
        proposed_recommendation_semantics_of(target)
        or confirmed_recommendation_semantics_of(target)
        or direction_choice
        or strength_level_choice
    )
    new_recommendation_semantics_mode = (
        review_path != "boom"
        and stamp_type == "recommendation"
        and has_new_recommendation_semantics
    )
    confirmed_semantics: dict[str, Any] | None = None
    if recommendation_review is not None:
        confirmed_semantics = review_confirmation
        previous = target.get(CONFIRMED_RECOMMENDATION_SEMANTICS_FIELD)
        legacy = target.pop(LEGACY_CONFIRMED_RECOMMENDATION_STRENGTH_FIELD, None)
        if confirmed_semantics != previous or legacy:
            if str(target.get("object_version") or "1.0") == review_semantics_base_version:
                target["object_version"] = bump_patch(review_semantics_base_version)
            if confirmed_semantics is None:
                target.pop(CONFIRMED_RECOMMENDATION_SEMANTICS_FIELD, None)
            else:
                target[CONFIRMED_RECOMMENDATION_SEMANTICS_FIELD] = confirmed_semantics
            stamp_canonical_hashes(target)
    elif decision == "approve" and new_recommendation_semantics_mode:
        confirmed_semantics = _resolve_semantics(target, direction_choice, strength_level_choice)
        if target.get(CONFIRMED_RECOMMENDATION_SEMANTICS_FIELD) != confirmed_semantics:
            if str(target.get("object_version") or "1.0") == review_semantics_base_version:
                target["object_version"] = bump_patch(review_semantics_base_version)
            target[CONFIRMED_RECOMMENDATION_SEMANTICS_FIELD] = confirmed_semantics
        target.pop(LEGACY_CONFIRMED_RECOMMENDATION_STRENGTH_FIELD, None)
        strength = None
        stamp_canonical_hashes(target)
    elif apply_type and confirmed != "recommendation":
        if target.get(CONFIRMED_RECOMMENDATION_SEMANTICS_FIELD):
            if str(target.get("object_version") or "1.0") == review_semantics_base_version:
                target["object_version"] = bump_patch(review_semantics_base_version)
            target.pop(CONFIRMED_RECOMMENDATION_SEMANTICS_FIELD, None)
            stamp_canonical_hashes(target)

    strength_allowed = (
        stamp_type == "outcome"
        or (stamp_type == "recommendation" and not new_recommendation_semantics_mode)
    )
    previous_strength = target.get("confirmed_recommendation_strength")
    if apply_type and confirmed and not strength_allowed and previous_strength:
        target.pop("confirmed_recommendation_strength", None)
        strength = None
        stamp_canonical_hashes(target)
    if not strength and decision == "approve" and stamp_type == "outcome":
        text = str((target.get("content") or {}).get("clean_text") or "")
        if is_geen_actie_outcome(text):
            mapped = map_geen_actie(text)
            strength = mapped["strength"]
            target["no_action"] = True
            metadata = target.setdefault("metadata", {})
            metadata["no_action"] = True
    if decision == "approve" and stamp_type == "outcome":
        effective = strength or target.get("confirmed_recommendation_strength")
        if not effective:
            raise ConsoleError("outcome_strength_required")
    if strength:
        if stamp_type not in {"recommendation", "outcome"}:
            raise ConsoleError("recommendation_strength_requires_recommendation")
        if not is_closed_recommendation_strength(strength):
            raise ConsoleError("unknown_recommendation_strength")
        if target.get("confirmed_recommendation_strength") != strength:
            if not apply_type:
                target["object_version"] = bump_patch(str(target.get("object_version") or "1.0"))
            target["confirmed_recommendation_strength"] = strength
            stamp_canonical_hashes(target)
    return strength, confirmed_semantics


def prepare_review_relations(target, *, current, actor_id, reviewer, object_id, parent_id,
                             relation_plan, review_semantics_base_version):
    """Bind the final source version after type and recommendation changes."""
    structural: list[dict[str, Any]] = []
    if parent_id and parent_id != object_id:
        parent = next(
            (row for row in current if row.get("object_id") == parent_id),
            None,
        )
        if parent is None:
            raise ConsoleError("knowledge_relation_target_missing")
        structural.append(
            {
                "relation_type": "child",
                "target_object_id": parent_id,
                "target_object_version": str(parent.get("object_version") or ""),
            }
        )
    else:
        for row in confirmed_knowledge_relations_of(target):
            if str(row.get("relation_type") or "") in STRUCTURAL_RELATION_TYPES:
                peer = next(
                    (
                        item
                        for item in current
                        if item.get("object_id") == row.get("target_object_id")
                    ),
                    None,
                )
                if peer is None or str(peer.get("object_version") or "") != str(
                    row.get("target_object_version") or ""
                ):
                    raise ConsoleError("knowledge_relation_target_stale")
                structural.append(row)
        if not structural and target.get("parent_object_id"):
            existing_parent_id = str(target.get("parent_object_id") or "")
            peer = next(
                (
                    item
                    for item in current
                    if item.get("object_id") == existing_parent_id
                ),
                None,
            )
            if peer is None:
                raise ConsoleError("knowledge_relation_target_missing")
            structural.append(
                {
                    "relation_type": "child",
                    "target_object_id": existing_parent_id,
                    "target_object_version": str(peer.get("object_version") or ""),
                }
            )

    relation_state_change = bool(relation_plan.get("state_change_required"))
    desired_parent = (
        parent_id
        if parent_id
        else str(target.get("parent_object_id") or "") or None
    )
    parent_state_change = target.get("parent_object_id") != desired_parent
    relation_mutation = relation_state_change or parent_state_change
    if (
        relation_mutation
        and str(target.get("object_version") or "1.0")
        == review_semantics_base_version
    ):
        target["object_version"] = bump_patch(review_semantics_base_version)
    final_source_version = str(target.get("object_version") or "1.0")
    try:
        confirmed_relation_set = build_confirmed_relation_set(
            relation_plan,
            final_source_version=final_source_version,
            structural_relations=structural,
        )
    except ValueError as exc:
        raise ConsoleError(str(exc)) from exc
    target[CONFIRMED_KNOWLEDGE_RELATIONS_FIELD] = confirmed_relation_set
    target["confirmed_relations"] = legacy_confirmed_mirror(
        confirmed_relation_set
    )
    target["parent_object_id"] = desired_parent
    target.pop(PROPOSED_KNOWLEDGE_RELATIONS_FIELD, None)
    if relation_mutation:
        metadata = target.setdefault("metadata", {})
        metadata["knowledge_relation_review"] = relation_review_evidence(
            relation_plan,
            confirmed_relations=confirmed_relation_set,
            reviewer_id=actor_id,
            reviewer_username=reviewer["username"],
            reviewed_at=utc_clock.utc_now(),
            source_version_after=final_source_version,
        )
    stamp_canonical_hashes(target)
    return confirmed_relation_set
