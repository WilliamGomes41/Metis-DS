"""Independent second decisions on the exact current object and its approval bindings."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from src import utc_clock
from src.console_error import ConsoleError, SNAPSHOT_OBJECT_WRITE_CONFLICT
from src.integrity_kernel import compute_canonical_object_hash, stamp_canonical_hashes
from src.publication.publish_authorization_v1 import invalidate_for_object, still_matches, tuple_record
from src.review import ko_transitions_v1
from src.review.beslisboom_path_v1 import review_path_for_klasse
from src.review.four_eyes_v1 import requires_four_eyes
from src.review.knowledge_path_v1 import content_reviewable
from src.review import review_authorization_v1 as authorization
from src.review.review_command_state_v1 import review_bindings_view
from src.review.review_duty_v1 import SECOND_REVIEW, exact_current_approver_ids, reviewer_route_for
from src.review.review_ledger import append_event
from src.review.review_policy_v1 import object_policy
from src.workflows import review_mutation_v1 as review_mutation


def _second_review_scope(self, actor_id, snapshot_id, object_id, expected_revision, interaction_evidence):
    """Shared checks of both second-review decisions; callers hold the snapshot mutation lock."""
    reviewer = authorization.require_human_reviewer(actor_id, require_role=self._require_role)
    envelope = self._envelope(snapshot_id)
    if actor_id not in set(envelope.get("named_reviewers") or []):
        raise ConsoleError("reviewer_not_named_on_snapshot")
    if interaction_evidence is not None:
        authorization.require_interaction(interaction_evidence, self._ledger_path)

    objects, revision = self.snapshot_objects_and_revision(snapshot_id)
    if expected_revision is not None and revision != expected_revision:
        raise ConsoleError(
            SNAPSHOT_OBJECT_WRITE_CONFLICT,
            current_revision=revision,
        )
    target = next((row for row in objects if row.get("object_id") == object_id), None)
    if target is None:
        raise ConsoleError("unknown_object")
    review_path = review_path_for_klasse(envelope["class"])
    source_fragments = None
    if review_path != "boom":
        if not content_reviewable(target):
            raise ConsoleError("content_duty_required")
        source_fragments = self._require_resolved_candidate_source(envelope, target)
    policy = object_policy(target)
    if policy != envelope.get("review_policy"):
        raise ConsoleError("review_policy_projection_mismatch")
    if policy is None and not requires_four_eyes(
        target, review_configuration=envelope.get("review_configuration"),
    ):
        raise ConsoleError("second_review_not_required")

    bindings = self.object_review_bindings(snapshot_id)
    return (reviewer, objects, revision, target, review_path, source_fragments, policy, bindings,
            exact_current_approver_ids(target, bindings))


def _require_independent_route(actor_id, approvers, target, review_path, bindings, source_fragments):
    if actor_id in set(approvers):
        raise ConsoleError("independent_second_reviewer_required")
    if review_path != "boom":
        route = reviewer_route_for(target, review_path=review_path, reviewer_id=actor_id,
                                   bindings=bindings, fragments=source_fragments)
        if not route or route["stage"] != SECOND_REVIEW or not route["actionable"]:
            raise ConsoleError("second_review_not_available")


def _load_version(console, snapshot_id, object_id, target):
    history = console._load_objects(snapshot_id)
    current_target = next(
        row for row in reversed(history)
        if row.get("object_id") == object_id
        and row.get("object_version") == target.get("object_version")
    )
    return history, current_target


def approve_second_review(
    self,
    *,
    actor_id: str,
    snapshot_id: str,
    object_id: str,
    expected_revision: str | None = None,
    interaction_evidence: dict[str, Any] | None = None,
    assessment: dict[str, Any] | None = None,
    evidence_not_applicable: bool = False,
) -> dict[str, Any]:
    """Approve one exact current tuple as the independent second reviewer.

    This mutation does not change canonical knowledge content, object
    version or canonical hash. It only adds the second exact review
    authorization and records audit evidence in the same store transaction.
    """

    with review_mutation.atomic_snapshot_mutation(self, snapshot_id):
        (reviewer, objects, revision, target, review_path, source_fragments, policy, bindings,
         approvers) = _second_review_scope(
            self, actor_id, snapshot_id, object_id, expected_revision, interaction_evidence,
        )
        assessment = ko_transitions_v1.command_assessment(assessment, interaction_evidence)
        if type(evidence_not_applicable) is not bool:
            raise ConsoleError('supporting_evidence_choice_invalid')
        completed = (policy is not None and actor_id in approvers) or (policy is None and len(approvers) >= 2)
        if completed and (assessment is not None or evidence_not_applicable):
            expected_evidence = {'version': 'ko-supporting-evidence-v1',
                'applicability': 'not_applicable' if evidence_not_applicable else 'linked'}
            if not any(row.get('reviewer_id') == actor_id and still_matches(row, target)
                    and row.get('assessment') == assessment
                    and row.get('supporting_evidence') == expected_evidence for row in bindings):
                raise ConsoleError('review_approval_replay_conflict')
        if policy is not None:
            if policy["primary"] not in approvers:
                raise ConsoleError("first_review_required")
            if actor_id in approvers:
                return deepcopy(target)
        elif len(approvers) >= 2:
            return deepcopy(target)
        if not approvers:
            raise ConsoleError("first_review_required")
        _require_independent_route(actor_id, approvers, target, review_path, bindings, source_fragments)
        self._require_open_original(snapshot_id, object_id)

        canonical_hash = compute_canonical_object_hash(target)
        binding = tuple_record(
            object_id=object_id,
            object_version=str(target.get("object_version") or ""),
            canonical_object_hash=canonical_hash,
            confirmed_object_type=target.get("confirmed_object_type"),
            reviewer=reviewer["username"],
            reviewer_id=actor_id,
            decision="approve",
        )
        binding["review_domain"] = "content" if review_path != "boom" else "decision_tree"
        binding["reviewed_at"] = utc_clock.utc_now()

        history, current_target = _load_version(self, snapshot_id, object_id, target)
        transition_evidence = ko_transitions_v1.apply_ko_event(current=target, prepared=current_target,
            event='approve_second', review_path=review_path, bindings=bindings,
            fragments=source_fragments, objects=objects,
            after_bindings=[*bindings, binding],
            assessment=assessment if assessment is not None else
                (interaction_evidence or {}).get('assessment'),
            evidence_not_applicable=evidence_not_applicable)
        binding.update(transition_evidence)
        new_bindings = deepcopy(review_bindings_view(self))
        rows = authorization.recorded_authorization(new_bindings.get(snapshot_id, []), binding, reviewer)
        new_bindings[snapshot_id] = rows

        self._commit_prepared_store(
            objects=(snapshot_id, history),
            bindings=new_bindings,
            expected_revision=revision,
            snapshot_id=snapshot_id,
            ledger_fn=lambda: append_event(
                self._ledger_path,
                event_type="second_review_approve",
                object_id=object_id,
                object_version=str(target.get("object_version") or ""),
                actor=reviewer["username"],
                details={
                    "snapshot_id": snapshot_id,
                    **transition_evidence,
                    "canonical_object_hash": canonical_hash,
                    "confirmed_object_type": target.get("confirmed_object_type"),
                    "first_approver_ids": list(approvers),
                    "second_reviewer_id": actor_id,
                    **(
                        {
                            "review_interaction": deepcopy(interaction_evidence),
                        }
                        if interaction_evidence is not None
                        else {}
                    ),
                },
            ),
        )
        return deepcopy(current_target)


def reject_second_review(
    self,
    *,
    actor_id: str,
    snapshot_id: str,
    object_id: str,
    comment: str,
    expected_revision: str | None = None,
    interaction_evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """#1064: the independent second reviewer rejects one exact current tuple.

    A final curatorial decision, like a first-review rejection: the version
    becomes rejected, the first approval of this version no longer counts
    (kept as history), and nothing is returned to anyone. Same authority
    checks as the second approval; one store transaction with the ledger.
    """
    if not isinstance(comment, str) or not comment.strip():
        raise ConsoleError("review_comment_required")
    with review_mutation.atomic_snapshot_mutation(self, snapshot_id):
        (reviewer, objects, revision, target, review_path, source_fragments, policy, bindings,
         approvers) = _second_review_scope(
            self, actor_id, snapshot_id, object_id, expected_revision, interaction_evidence,
        )
        if review_path == "boom":
            raise ConsoleError("second_review_not_available")
        if (policy is not None and policy["primary"] not in approvers) or not approvers:
            raise ConsoleError("first_review_required")
        _require_independent_route(actor_id, approvers, target, review_path, bindings, source_fragments)
        self._require_open_original(snapshot_id, object_id)

        canonical_hash = compute_canonical_object_hash(target)
        history, current_target = _load_version(self, snapshot_id, object_id, target)
        reviewed_at = utc_clock.utc_now()
        governance = current_target.setdefault("governance", {})
        governance.update(validation_status="rejected", validated_by=reviewer["username"],
                          validation_date=reviewed_at[:10])
        governance["second_review"] = {**(governance.get("second_review") or {}), "required": True,
            "status": "rejected", "reviewer": reviewer["username"], "review_date": reviewed_at}
        # Governance only: the canonical content and its hash do not change.
        stamp_canonical_hashes(current_target)
        after = invalidate_for_object(bindings, object_id)
        ko_transitions_v1.apply_ko_event(current=target, prepared=current_target, event="reject", review_path=review_path,
                       bindings=bindings, fragments=source_fragments, objects=objects, after_bindings=after)
        new_bindings = deepcopy(review_bindings_view(self))
        new_bindings[snapshot_id] = invalidate_for_object(new_bindings.get(snapshot_id, []), object_id)

        self._commit_prepared_store(
            objects=(snapshot_id, history),
            bindings=new_bindings,
            expected_revision=revision,
            snapshot_id=snapshot_id,
            ledger_fn=lambda: append_event(
                self._ledger_path,
                event_type="second_review_reject",
                object_id=object_id,
                object_version=str(target.get("object_version") or ""),
                actor=reviewer["username"],
                details={
                    "snapshot_id": snapshot_id,
                    "comment": comment.strip(),
                    "canonical_object_hash": canonical_hash,
                    "first_approver_ids": list(approvers),
                    "second_reviewer_id": actor_id,
                    **({"review_interaction": deepcopy(interaction_evidence)}
                       if interaction_evidence is not None else {}),
                },
            ),
        )
        return deepcopy(current_target)
