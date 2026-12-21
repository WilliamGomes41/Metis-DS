"""Apply one first review or an authorised structured revision in the existing mutation scope."""
from __future__ import annotations

import json
from copy import deepcopy
from typing import Any, Iterable

from src import integrity_kernel, utc_clock
from src.console_error import ConsoleError, SNAPSHOT_OBJECT_WRITE_CONFLICT
from src.integrity_kernel import compute_canonical_object_hash, stamp_canonical_hashes
from src.knowledge_relations_v1 import (
    CONFIRMED_FIELD as CONFIRMED_KNOWLEDGE_RELATIONS_FIELD,
    PROPOSED_FIELD as PROPOSED_KNOWLEDGE_RELATIONS_FIELD,
)
from src.publication.publish_authorization_v1 import invalidate_for_object, still_matches, tuple_record
from src.review import knowledge_path_v1, ko_transitions_v1, review_policy_v1, review_workflow_v3, source_discrepancy_v1
from src.review.beslisboom_path_v1 import (
    is_confirmable_type_for_path,
    outcome_review_errors,
    review_path_for_klasse,
)
from src.review.first_review_audit_v1 import prepare_review_event
from src.review.first_review_preparation_v1 import (
    prepare_review_relations,
    prepare_review_type,
    validate_review_choices,
)
from src.review.four_eyes_v1 import mark_four_eyes_on_object
from src.review.knowledge_relation_review_v1 import (
    has_semantic_relation_review,
    plan_semantic_relation_review,
)
from src.review.relation_confirmation_v1 import prepare_relation_confirmation
from src.review import review_authorization_v1 as authorization
from src.review.review_cockpit_v1 import (
    SUITABILITY_VALUES,
    confirmable_proposed_type,
    found_under_path,
    map_eindoordeel,
    merge_heading_parent_relations,
    resolve_found_under_parent,
    review_passage_record,
    review_passage_requested,
)
from src.review.review_command_state_v1 import review_bindings_view
from src.review.review_duty_v1 import SECOND_REVIEW, review_duty_for, reviewer_route_for
from src.review.revision_workflow import with_current_revision
from src.vorming import source_accountability_v1, source_reference_primitives_v1
from src.vorming.admission_gate_v1 import is_admission_blocked
from src.vorming.passage_register_v1 import apply_register_from_review
from src.vorming.recommendation_semantics_v1 import (
    CONFIRMED_FIELD as CONFIRMED_RECOMMENDATION_SEMANTICS_FIELD,
    LEGACY_CONFIRMED_FIELD as LEGACY_CONFIRMED_RECOMMENDATION_STRENGTH_FIELD,
)
from src.workflows import review_mutation_v1 as review_mutation


def apply_review_submission(self, **command: Any) -> list[dict[str, Any]]:
    """Run ordinary review inside the caller's command, without repair authority."""
    self._require_mutable_working_revision(str(command.get("snapshot_id") or ""))
    self._review_with_repair_gate(**command)
    return self._review_with_follow_up(**command)


def apply_review_decision(
    self, repair=None, /, *,
    actor_id: str,
    snapshot_id: str,
    object_id: str,
    decision: str = "",
    comment: str | None = None,
    proposed_correction: str | None = None,
    confirmed_object_type: str | None = None,
    recommendation_strength: str | None = None,
    recommendation_direction: str | None = None,
    recommendation_strength_level: str | None = None,
    recommendation_review_action: str | None = None,
    recommendation_proposal_token: str | None = None,
    relation_choices: Iterable[str] | None = None,
    relation_review_ack: bool = False,
    suitability: str | None = None,
    eindoordeel: str | None = None,
    documentpositie_action: str | None = None,
    found_under: str | None = None,
    parent_choice: str | None = None,
    type_action: str | None = None,
    expected_revision: str | None = None,
    interaction_evidence: dict[str, Any] | None = None,
    source_discrepancy: Iterable[str] | None = None,
    assessment: dict[str, Any] | None = None,
    evidence_not_applicable: bool = False,
) -> list[dict[str, Any]]:
    """Validate the command, prepare the revision and persist it with its review evidence."""
    with review_mutation.atomic_snapshot_mutation(self, snapshot_id):
        reviewer = authorization.require_human_reviewer(actor_id, require_role=self._require_role)
        envelope = self._envelope(snapshot_id)
        if actor_id not in envelope["named_reviewers"]:
            raise ConsoleError("reviewer_not_named_on_snapshot")
        mapped = map_eindoordeel(eindoordeel or "", decision)
        if mapped:
            decision = mapped
        if decision == 'approve':
            assessment = ko_transitions_v1.command_assessment(assessment, interaction_evidence)
        if interaction_evidence is not None:
            authorization.require_interaction(interaction_evidence, self._ledger_path)
        if decision in {"revise", "reject"} and not str(comment or "").strip():
            raise ConsoleError("review_comment_required")
        discrepancy = source_discrepancy_v1.normalize(source_discrepancy)
        source_discrepancy_v1.assert_allowed(discrepancy, decision)
        rejecting = decision == "reject"
        if rejecting:
            confirmed_object_type = None
            recommendation_strength = None
            recommendation_direction = None
            recommendation_strength_level = None
            relation_choices = None
        current = self.snapshot_objects(snapshot_id, for_update=True)
        target = next((row for row in current if row["object_id"] == object_id), None)
        if target is None:
            raise ConsoleError("unknown_object")
        current_revision = self.objects_revision(snapshot_id)
        if expected_revision is not None:
            if current_revision != expected_revision:
                raise ConsoleError(SNAPSHOT_OBJECT_WRITE_CONFLICT, current_revision=current_revision)
        policy = review_policy_v1.object_policy(target)
        if policy != envelope.get("review_policy"):
            raise ConsoleError("review_policy_projection_mismatch")
        if policy is not None and decision == "approve" and actor_id != policy["primary"]:
            raise ConsoleError("primary_review_required")
        quality_before = deepcopy(target)
        if decision == "approve" and source_reference_primitives_v1.role_of(target):
            raise ConsoleError("source_context_not_knowledge")
        if not rejecting and type_action == "dit_klopt" and not confirmed_object_type:
            confirmed_object_type = confirmable_proposed_type(target) or None
        parent_id = ""
        if not rejecting:
            parent_id = (parent_choice or "").strip()
            if not parent_id and documentpositie_action == "dit_klopt":
                parent_id = resolve_found_under_parent(target, current)
        store_passage = review_passage_requested(
            suitability=suitability or "",
            eindoordeel=eindoordeel or "",
            type_action=type_action or "",
            documentpositie_action=documentpositie_action or "",
            found_under=found_under or "",
            parent_choice=parent_choice or "",
        )
        path_text = (found_under or "").strip()
        if store_passage and not path_text:
            path_text = found_under_path(target)
        if (eindoordeel or "").strip() and (suitability or "").strip() not in SUITABILITY_VALUES:
            raise ConsoleError("suitability_required")
        if decision not in {"approve", "revise", "reject", "later"}:
            raise ConsoleError("invalid_review_decision")
        confirmed = confirmed_object_type
        if not confirmed and target.get("confirmed_object_type"):
            confirmed = target["confirmed_object_type"]
        apply_type = bool(confirmed_object_type)
        review_path = review_path_for_klasse(envelope["class"])
        binding_authority = self.object_review_bindings(snapshot_id)
        source_fragments = None
        if review_path != "boom" and knowledge_path_v1.content_reviewable(target):
            source_fragments = self._require_resolved_candidate_source(envelope, target)
        relation_choices = tuple(relation_choices or ())
        if type(evidence_not_applicable) is not bool:
            raise ConsoleError("supporting_evidence_choice_invalid")
        command_hash = integrity_kernel.stable_hash({
            **({'assessment': assessment} if assessment is not None else {}),
            **({"evidence_not_applicable": True} if evidence_not_applicable else {}),
            # Present only when reported, so earlier command hashes stay valid.
            **({"source_discrepancy": discrepancy} if discrepancy else {}),
            **({"recommendation_review_action": recommendation_review_action,
                "recommendation_proposal_token": recommendation_proposal_token}
               if recommendation_review_action is not None else {}),
            "decision": decision, "confirmed_object_type": confirmed_object_type,
            "recommendation_strength": recommendation_strength,
            "recommendation_direction": recommendation_direction,
            "recommendation_strength_level": recommendation_strength_level,
            "relation_choices": sorted(relation_choices or ()), "relation_review_ack": relation_review_ack,
            "suitability": suitability, "eindoordeel": eindoordeel,
            "documentpositie_action": documentpositie_action, "found_under": found_under,
            "parent_choice": parent_choice, "type_action": type_action,
            "comment": comment, "proposed_correction": proposed_correction,
        })
        current_duty = review_duty_for(target, review_path=review_path,
                                      bindings=binding_authority, fragments=source_fragments)
        route = reviewer_route_for(target, review_path=review_path, reviewer_id=actor_id,
                                   bindings=binding_authority, fragments=source_fragments)
        if decision == "approve" and review_path != "boom" and (
            knowledge_path_v1.is_structural_projection(target) or confirmed == "heading"
        ):
            raise ConsoleError("structure_confirmation_command_required")
        if decision == "approve" and (review_path == "boom" or not current_duty):
            if any(
                row.get("reviewer_id") == actor_id and row.get("decision") == "approve"
                and row.get("review_command_hash") == command_hash and still_matches(row, target)
                for row in binding_authority
            ):
                # An exact semantic duplicate has no transition, audit or additional authority.
                return deepcopy(current)
        review_domain = "content"
        if review_path != "boom":
            if knowledge_path_v1.is_structural_projection(target):
                review_domain = "structure"
            elif source_accountability_v1.is_source_record(target):
                review_domain = "source_disposition"
                if decision == "approve" or apply_type:
                    raise ConsoleError("source_context_not_knowledge")
            elif not knowledge_path_v1.content_reviewable(target):
                review_domain = "technical_repair"
            if decision == "approve":
                if is_admission_blocked(target, review_path=review_path):
                    raise ConsoleError("blocked_candidate_not_reviewable")
                if not current_duty:
                    raise ConsoleError("content_duty_required")
            if review_domain == "content" and (
                not current_duty or not route or not route.get("actionable")
            ):
                raise ConsoleError("content_duty_required")
        if discrepancy and review_domain != "content":
            raise ConsoleError("source_discrepancy_not_applicable")
        if (current_duty and current_duty.get("stage") == SECOND_REVIEW
                and decision != "revise"):
            raise ConsoleError("second_review_command_required")
        if decision == "approve" or apply_type:
            if review_path != "boom" and knowledge_path_v1.content_reviewable(target):
                self._require_resolved_candidate_source(envelope, target)
        recommendation_review = None
        review_confirmation = None
        if decision != "later":
            if source_accountability_v1.is_source_record(target) and (decision == "approve" or apply_type):
                raise ConsoleError("source_context_not_knowledge")
            if is_admission_blocked(target, review_path=review_path) and (
                decision == "approve" or apply_type
            ):
                raise ConsoleError("blocked_candidate_not_reviewable")
            if decision == "approve" or apply_type:
                self._require_open_original(snapshot_id, object_id)
            if decision == "approve":
                if not is_confirmable_type_for_path(confirmed, review_path):
                    raise ConsoleError("unknown_object_type")
                apply_type = True
            if apply_type and confirmed and not is_confirmable_type_for_path(confirmed, review_path):
                raise ConsoleError("unknown_object_type")
            if decision == "approve" and confirmed == "outcome":
                errors = outcome_review_errors(target, peers=current)
                if errors:
                    raise ConsoleError("outcome_review_failed", ",".join(errors))
            review_confirmation, recommendation_review = validate_review_choices(
                target, decision=decision, review_path=review_path, apply_type=apply_type, confirmed=confirmed,
                recommendation_strength=recommendation_strength, recommendation_direction=recommendation_direction,
                recommendation_strength_level=recommendation_strength_level,
                recommendation_review_action=recommendation_review_action,
                recommendation_proposal_token=recommendation_proposal_token,
            )
        d4_relation_review = (
            decision == "approve"
            and review_path != "boom"
            and has_semantic_relation_review(target)
        )
        relation_plan: dict[str, Any] | None = None
        if d4_relation_review:
            if not relation_review_ack:
                raise ConsoleError("knowledge_relation_review_required")
            try:
                relation_plan = plan_semantic_relation_review(
                    target,
                    objects=current,
                    selected_choices=list(relation_choices or []),
                    source_type=str(
                        confirmed
                        or target.get("confirmed_object_type")
                        or target.get("proposed_object_type")
                        or target.get("object_type")
                        or ""
                    ),
                )
            except ValueError as exc:
                raise ConsoleError(str(exc)) from exc
        relation_history = None
        relation_bindings = None
        if parent_id and parent_id != object_id and not d4_relation_review:
            target, relation_history, relation_bindings = prepare_relation_confirmation(
                self, snapshot_id=snapshot_id, object_id=object_id, current=current, actor=reviewer["username"],
                relations=merge_heading_parent_relations(target.get("confirmed_relations"), parent_id))
            current = list({row["object_id"]: row for row in relation_history}.values())
        passage = (
            review_passage_record(
                suitability=suitability or "",
                eindoordeel=eindoordeel or "",
                type_action=type_action or "",
                documentpositie_action=documentpositie_action or "",
                found_under=path_text,
                parent_object_id=parent_id,
            )
            if store_passage
            else None
        )
        if decision == "later":
            saved = deepcopy(target)
            if passage:
                metadata = saved.setdefault("metadata", {})
                metadata["review_passage"] = passage
                saved = apply_register_from_review(saved, suitability=suitability or "")
            saved = self._prepare_knowledge_revision(snapshot_id, target, saved,
                reason="review context change", actor=reviewer["username"])
            history = with_current_revision(
                relation_history if relation_history is not None else self._load_objects(snapshot_id), saved)
            ko_transitions_v1.apply_ko_event(current=target, prepared=saved, event='later',
                review_path=review_path, bindings=binding_authority, fragments=source_fragments,
                after_bindings=relation_bindings.get(snapshot_id, []) if relation_bindings is not None else binding_authority)
            self._commit_prepared_store(objects=(snapshot_id, history), bindings=relation_bindings,
                expected_revision=current_revision, snapshot_id=snapshot_id)
            return deepcopy(self.snapshot_objects(snapshot_id))
        target = deepcopy(target)
        revision_predecessor = deepcopy(target)
        review_semantics_base_version = str(target.get("object_version") or "1.0")
        strength, confirmed_semantics = prepare_review_type(
            target, current=current, decision=decision, review_path=review_path,
            review_semantics_base_version=review_semantics_base_version,
            apply_type=apply_type, confirmed=confirmed, recommendation_review=recommendation_review,
            review_confirmation=review_confirmation, recommendation_strength=recommendation_strength,
            recommendation_direction=recommendation_direction,
            recommendation_strength_level=recommendation_strength_level,
        )
        reviewed_at = utc_clock.utc_now()
        confirmed_relation_set = None
        if d4_relation_review and relation_plan is not None:
            confirmed_relation_set = prepare_review_relations(
                target, current=current, actor_id=actor_id, reviewer=reviewer, object_id=object_id,
                parent_id=parent_id, relation_plan=relation_plan, reviewed_at=reviewed_at,
                review_semantics_base_version=review_semantics_base_version,
            )
        if passage:
            target.setdefault("metadata", {})["review_passage"] = dict(passage)
            target = apply_register_from_review(target, suitability=(
                "geen_kenniseenheid" if rejecting else suitability or ""))
        target = self._prepare_knowledge_revision(snapshot_id, revision_predecessor, target,
            reason="review semantic confirmation/change", actor=reviewer["username"])
        if confirmed_relation_set is not None:
            confirmed_relation_set = deepcopy(target.get(CONFIRMED_KNOWLEDGE_RELATIONS_FIELD) or [])
        current = [target if row["object_id"] == object_id else row for row in current]
        if decision == "revise":
            ko_transitions_v1.consume_revision(repair, self, actor_id, snapshot_id, quality_before, current_revision, comment)
        track = target["governance"]["review_track"]
        payload = {
            "object_id": object_id,
            "decision": decision,
            "reviewer": reviewer["username"],
            "review_date": reviewed_at[:10],
            "reviewed_canonical_object_hash": compute_canonical_object_hash(target),
            "comment": comment or "",
            "proposed_correction": proposed_correction or "",
        }
        if interaction_evidence is not None:
            payload["review_interaction"] = deepcopy(interaction_evidence)
        updated, report = review_workflow_v3._apply_review_state(
            current,
            [payload],
            track=track,
            schema_path=self.schema_path,
            ledger_path=None,
        )
        if report["errors"]:
            raise ConsoleError("review_failed", json.dumps(report["errors"], ensure_ascii=False))
        history = relation_history if relation_history is not None else self._load_objects(snapshot_id)
        updated_target = next(row for row in updated if row["object_id"] == object_id)
        passage_meta = dict(passage) if passage else {}
        if passage_meta:
            metadata = updated_target.setdefault("metadata", {})
            metadata["review_passage"] = passage_meta
            updated_target = apply_register_from_review(
                updated_target,
                suitability=(
                    "geen_kenniseenheid"
                    if rejecting
                    else suitability or ""
                ),
            )
        if confirmed and updated_target.get("object_type") != "document":
            updated_target["confirmed_object_type"] = confirmed
            updated_target["object_type"] = confirmed
            mark_four_eyes_on_object(updated_target, confirmed_type=confirmed)
            stamp_canonical_hashes(updated_target)
        if target.get("confirmed_relations"):
            updated_target["confirmed_relations"] = target["confirmed_relations"]
        elif d4_relation_review:
            updated_target["confirmed_relations"] = []
        if confirmed_relation_set is not None:
            updated_target[CONFIRMED_KNOWLEDGE_RELATIONS_FIELD] = deepcopy(
                confirmed_relation_set
            )
            updated_target.pop(PROPOSED_KNOWLEDGE_RELATIONS_FIELD, None)
            updated_target["parent_object_id"] = target.get("parent_object_id")
            relation_review = (target.get("metadata") or {}).get(
                "knowledge_relation_review"
            )
            if isinstance(relation_review, dict):
                metadata = updated_target.setdefault("metadata", {})
                metadata["knowledge_relation_review"] = deepcopy(relation_review)
            stamp_canonical_hashes(updated_target)
        if confirmed_semantics is not None:
            updated_target[CONFIRMED_RECOMMENDATION_SEMANTICS_FIELD] = confirmed_semantics
            updated_target.pop(LEGACY_CONFIRMED_RECOMMENDATION_STRENGTH_FIELD, None)
            stamp_canonical_hashes(updated_target)
        elif apply_type and confirmed and confirmed != "recommendation":
            updated_target.pop(CONFIRMED_RECOMMENDATION_SEMANTICS_FIELD, None)
            stamp_canonical_hashes(updated_target)
        if strength:
            updated_target["confirmed_recommendation_strength"] = strength
            stamp_canonical_hashes(updated_target)
        elif apply_type and confirmed and confirmed not in {"recommendation", "outcome"}:
            updated_target.pop("confirmed_recommendation_strength", None)
            stamp_canonical_hashes(updated_target)
        if target.get("no_action"):
            updated_target["no_action"] = True
            metadata = updated_target.setdefault("metadata", {})
            metadata["no_action"] = True
            stamp_canonical_hashes(updated_target)
        updated_target["governance"]["review_snapshot_hash"] = compute_canonical_object_hash(updated_target)
        history = with_current_revision(history, updated_target)
        new_bindings = deepcopy(relation_bindings if relation_bindings is not None else review_bindings_view(self))
        if decision == "approve":
            binding = tuple_record(
                object_id=object_id,
                object_version=updated_target["object_version"],
                canonical_object_hash=compute_canonical_object_hash(updated_target),
                confirmed_object_type=updated_target.get("confirmed_object_type"),
                reviewer=reviewer["username"],
                reviewer_id=actor_id,
                decision=decision,
            )
            binding["review_domain"] = review_domain if review_path != "boom" else "decision_tree"
            binding["reviewed_at"] = reviewed_at
            binding["review_command_hash"] = command_hash
            transition_evidence = ko_transitions_v1.apply_ko_event(current=revision_predecessor,
                prepared=updated_target, event='approve', review_path=review_path,
                bindings=binding_authority, fragments=source_fragments,
                after_bindings=[*binding_authority, binding], objects=updated,
                assessment=assessment if assessment is not None else
                    (interaction_evidence or {}).get('assessment'),
                evidence_not_applicable=evidence_not_applicable)
            binding.update(transition_evidence)
            if passage_meta:
                binding["suitability"] = passage_meta.get("suitability")
                binding["eindoordeel"] = passage_meta.get("eindoordeel")
                binding["documentpositie"] = passage_meta.get("documentpositie")
            # Retain historical exact tuples. Current authority matches only this tuple.
            rows = authorization.recorded_authorization(new_bindings.get(snapshot_id, []), binding, reviewer)
            new_bindings[snapshot_id] = rows
        else:
            new_bindings[snapshot_id] = invalidate_for_object(
                new_bindings.get(snapshot_id, []),
                object_id,
            )
            transition_evidence = ko_transitions_v1.apply_ko_event(current=revision_predecessor,
                prepared=updated_target, event='correct' if decision == 'revise' else decision,
                review_path=review_path, bindings=binding_authority, fragments=source_fragments,
                after_bindings=new_bindings.get(snapshot_id, []))
        ledger_fn = prepare_review_event(
            self._ledger_path, envelope=envelope, quality_before=quality_before, updated_target=updated_target,
            track=track, decision=decision, snapshot_id=snapshot_id, object_id=object_id,
            reviewer=reviewer, actor_id=actor_id, review_domain=review_domain,
            transition_evidence=transition_evidence, comment=comment, proposed_correction=proposed_correction,
            interaction_evidence=interaction_evidence, recommendation_review=recommendation_review,
        )
        self._commit_prepared_store(
            objects=(snapshot_id, history),
            envelopes=None,
            bindings=new_bindings,
            expected_revision=current_revision,
            snapshot_id=snapshot_id,
            ledger_fn=ledger_fn,
        )
        return deepcopy(updated)
