"""D5.1 read-only ReviewDuty domain projection.

A ReviewDuty is not persisted. It is derived from the current KnowledgeObject
state and existing review governance. Durable review authority remains the
exact object version/hash review binding.

This module deliberately performs no writes and creates no task store.
"""
from __future__ import annotations
from src.request_diagnostics_v1 import diagnostic_phase

from typing import Any, Iterable
from src.review.review_card_facts_v1 import preserve_review_sources as preserve_fragments

from src.vorming.admission_gate_v1 import GATE_ALLOWED, GATE_BLOCKED, admission_of, is_admission_blocked
from src.object_taxonomy_v1 import review_priority_rank
from src.review.review_lane_v1 import inferred_review_path, review_lane
from src.review.four_eyes_v1 import content_requires_four_eyes, requires_four_eyes, reviewer_is_agent
from src.knowledge_relations_v1 import (
    confirmed_knowledge_relations_of,
    proposed_knowledge_relations_of,
)


FIRST_REVIEW = "first_review"
SECOND_REVIEW = "second_review"

LANE_STRUCTURE = "structure"
LANE_CONTEXTUAL = "contextual"
LANE_BATCH = "batch"

_BATCH_TYPES = frozenset({"definition", "explanation"})
_CONTEXTUAL_TYPES = frozenset(
    {"recommendation", "condition", "exception", "node", "outcome"}
)


def authoritative_review_type(obj: dict[str, Any]) -> str:
    confirmed = str(obj.get("confirmed_object_type") or "").strip()
    if confirmed:
        return confirmed
    stored = str(obj.get("object_type") or "").strip()
    if stored and stored != "unclassified":
        return stored
    return str(obj.get("proposed_object_type") or "").strip()


def exact_current_approver_ids(
    obj: dict[str, Any],
    bindings: Iterable[dict[str, Any]],
) -> tuple[str, ...]:
    """Unique human approvers whose binding still matches this exact tuple."""

    from src.vorming.admission_gate_v1 import is_boom_object
    from src.review.knowledge_path_v1 import content_reviewable
    if not is_boom_object(obj) and not content_reviewable(obj):
        return ()
    object_id = str(obj.get("object_id") or "")
    object_version = str(obj.get("object_version") or "")
    confirmed_type = str(obj.get("confirmed_object_type") or "")
    from src.review.review_card_facts_v1 import projection_hash
    canonical_hash = None
    seen: set[str] = set()
    out: list[str] = []
    for row in bindings:
        if not row.get("valid") or str(row.get("decision") or "") != "approve":
            continue
        if reviewer_is_agent(row):
            continue
        domain = str(row.get("review_domain") or "")
        if domain and domain != ("decision_tree" if is_boom_object(obj) else "content"):
            continue
        reviewer_id = str(row.get("reviewer_id") or row.get("reviewer_account_id") or "")
        if not reviewer_id or reviewer_id in seen:
            continue
        if str(row.get("object_id") or "") != object_id:
            continue
        if str(row.get("object_version") or "") != object_version:
            continue
        if str(row.get("confirmed_object_type") or "") != confirmed_type:
            continue
        # Without a potentially matching approval there is no hash to compare.
        # Keep the exact authoritative hash check for every matching tuple.
        if canonical_hash is None:
            canonical_hash = projection_hash(obj)
        if str(row.get("canonical_object_hash") or "") != canonical_hash:
            continue
        seen.add(reviewer_id)
        out.append(reviewer_id)
    return tuple(out)


def _terminal_without_open_review(obj: dict[str, Any]) -> bool:
    governance = obj.get("governance")
    status = (
        str(governance.get("validation_status") or "")
        if isinstance(governance, dict)
        else ""
    )
    return status in {"rejected", "superseded", "revise"}


def review_stage(
    obj: dict[str, Any],
    *,
    review_path: str,
    bindings: Iterable[dict[str, Any]] | None = None,
    fragments: Iterable[dict[str, Any]] | None = None,
) -> str | None:
    """Return the open review stage from current tuple approvals.

    Bindings are the durable approval authority. Governance remains useful
    metadata, but a stale/pending second-review flag cannot reopen a tuple that
    already has two independent current human approvals.
    """

    from src.review.knowledge_path_v1 import content_reviewable, source_lineage_resolves
    from src.vorming.admission_gate_v1 import is_boom_object
    from src.vorming.source_accountability_v1 import is_source_record
    if review_path == "boom" and not is_boom_object(obj):
        return None
    # Boom construction keeps its current duty until that creator is cut.
    # On every other path only a content-reviewable knowledge candidate opens a duty.
    if review_path != "boom" and (not content_reviewable(obj)
                                  or not source_lineage_resolves(obj, fragments=fragments)):
        return None
    if review_path != "boom":
        source = obj.get("source") or {}
        admission = admission_of(obj)
        if (admission.get("source_hash") and admission["source_hash"] != source.get("source_checksum")
                or admission.get("document_version") and admission["document_version"] != source.get("version")):
            return None
    if is_source_record(obj):
        return None
    if str(obj.get("object_type") or "") == "document":
        return None
    if _terminal_without_open_review(obj):
        return None
    gate = str(admission_of(obj).get("gate_result") or "")
    if gate == GATE_BLOCKED and (review_path != "boom" or (obj.get("metadata") or {}).get("decision_unit_construction")):
        return None
    confirmed = str(obj.get("confirmed_object_type") or "").strip()
    # A non-allowed gate stays out, including after confirmation.
    # Headings never use this branch: content_reviewable already refused them.
    if (
        review_path != "boom"
        and gate != GATE_ALLOWED
        and not (confirmed and not gate)
    ):
        return None

    # Governance is a compatibility mirror, never exact-current approval authority.
    bindings = tuple(bindings or ())
    approvers = exact_current_approver_ids(obj, bindings)
    from src.review.review_policy_v1 import object_policy, required_reviewers
    policy = object_policy(obj)
    if policy is not None:
        if policy["primary"] not in approvers:
            return FIRST_REVIEW
        if required_reviewers(policy) - set(approvers):
            return SECOND_REVIEW
        return None
    four_eyes = requires_four_eyes(
        obj,
        confirmed_type=str(obj.get("confirmed_object_type") or "") or None,
    )
    if not approvers:
        return FIRST_REVIEW
    if four_eyes and len(approvers) == 1:
        return SECOND_REVIEW
    return None




def _relation_review_required(obj: dict[str, Any]) -> bool:
    return bool(
        proposed_knowledge_relations_of(obj)
        or confirmed_knowledge_relations_of(obj)
    )


def _section_path(obj: dict[str, Any]) -> tuple[str, ...]:
    admission = admission_of(obj)
    raw = admission.get("section_path")
    if not raw:
        structure = obj.get("structure")
        raw = structure.get("section_path") if isinstance(structure, dict) else []
    return tuple(str(part).strip() for part in raw or [] if str(part).strip())


def review_duty_lane(
    obj: dict[str, Any],
    *,
    review_path: str,
    stage: str,
) -> str | None:
    obj_type = authoritative_review_type(obj)
    if review_path != "boom" and obj_type == "heading":
        return None

    if stage == SECOND_REVIEW:
        return LANE_CONTEXTUAL

    if review_path == "boom" and obj_type == "path":
        return LANE_STRUCTURE

    if (
        obj_type in _CONTEXTUAL_TYPES
        or content_requires_four_eyes(obj)
        or requires_four_eyes(obj)
        or _relation_review_required(obj)
    ):
        return LANE_CONTEXTUAL

    uncertainty = obj.get("uncertainty")
    risk = obj.get("risk")
    if (
        review_path != "boom"
        and obj_type in _BATCH_TYPES
        and admission_of(obj).get("gate_result") == GATE_ALLOWED
        and _section_path(obj)
        and not (
            isinstance(uncertainty, dict)
            and bool(uncertainty.get("has_uncertainty"))
        )
        and not (
            isinstance(risk, dict)
            and (
                str(risk.get("level") or "") == "high"
                or bool(risk.get("requires_second_review"))
            )
        )
    ):
        return LANE_BATCH

    return LANE_CONTEXTUAL


def review_duty_for(
    obj: dict[str, Any],
    *,
    review_path: str,
    bindings: Iterable[dict[str, Any]] | None = None,
    fragments: Iterable[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Project the one currently open human review duty for this object.

    One object can have at most one open duty at a time: first review takes
    precedence until approved; then an independent second review may become
    open.
    """

    stage = review_stage(
        obj,
        review_path=review_path,
        bindings=bindings,
        fragments=fragments,
    )
    if stage is None:
        return None

    provenance = obj.get("provenance")
    canonical_hash = (
        str(provenance.get("canonical_object_hash") or "")
        if isinstance(provenance, dict)
        else ""
    )
    return {
        "object_id": str(obj.get("object_id") or ""),
        "object_version": str(obj.get("object_version") or ""),
        "canonical_object_hash": canonical_hash,
        "stage": stage,
        "lane": review_duty_lane(obj, review_path=review_path, stage=stage),
        "object_type": authoritative_review_type(obj),
    }


def review_duties(
    objects: Iterable[dict[str, Any]],
    *,
    review_path: str,
    bindings: Iterable[dict[str, Any]] | None = None,
    fragments: Iterable[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    bindings = tuple(bindings or ())
    fragments = preserve_fragments(fragments) if fragments is not None else None
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for obj in objects:
        duty = review_duty_for(
            obj,
            review_path=review_path,
            bindings=bindings,
            fragments=fragments,
        )
        if duty is None:
            continue
        key = (
            duty["object_id"],
            duty["object_version"],
            duty["stage"],
        )
        if key in seen:
            continue
        seen.add(key)
        out.append(duty)
    return out


def review_duty_counts(
    objects: Iterable[dict[str, Any]],
    *,
    review_path: str,
    bindings: Iterable[dict[str, Any]] | None = None,
    fragments: Iterable[dict[str, Any]] | None = None,
) -> dict[str, int]:
    duties = review_duties(
        objects,
        review_path=review_path,
        bindings=bindings,
        fragments=fragments,
    )
    return _duty_counts(duties)


def _duty_counts(duties):
    return {
        "review_duties": len(duties),
        "first_review_duties": sum(
            duty["stage"] == FIRST_REVIEW for duty in duties
        ),
        "second_review_duties": sum(
            duty["stage"] == SECOND_REVIEW for duty in duties
        ),
        "structure_review_duties": sum(
            duty["lane"] == LANE_STRUCTURE for duty in duties
        ),
        "contextual_review_duties": sum(
            duty["lane"] == LANE_CONTEXTUAL for duty in duties
        ),
        "batch_review_duties": sum(
            duty["lane"] == LANE_BATCH for duty in duties
        ),
    }


def reviewer_route_for(
    obj: dict[str, Any],
    *,
    review_path: str,
    reviewer_id: str,
    bindings: Iterable[dict[str, Any]] = (),
    fragments: Iterable[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Actor-specific actionability over one current ReviewDuty."""

    bindings = tuple(bindings)
    fragments = preserve_fragments(fragments) if fragments is not None else None
    duty = review_duty_for(
        obj,
        review_path=review_path,
        bindings=bindings,
        fragments=fragments,
    )
    if duty is None:
        return None

    return _route_for_duty(obj, duty, reviewer_id=reviewer_id, bindings=bindings)


def _route_for_duty(obj, duty, *, reviewer_id, bindings):

    approvers = exact_current_approver_ids(obj, bindings)
    already_approved = reviewer_id in set(approvers)
    stage = str(duty["stage"])
    actionable = not already_approved and not reviewer_is_agent({"reviewer_id": reviewer_id})
    from src.review.review_policy_v1 import object_policy, required_reviewers
    policy = object_policy(obj)
    if policy is not None:
        required = required_reviewers(policy)
        if stage == FIRST_REVIEW:
            allowed = reviewer_id == policy["primary"]
        else:
            allowed = reviewer_id in required
        actionable = actionable and allowed
    canonical_task = (
        "second_review"
        if stage == SECOND_REVIEW
        else str(duty["lane"])
    )
    return {
        **duty,
        "canonical_task": canonical_task,
        "actionable": actionable,
        "waiting_for_other_reviewer": stage == SECOND_REVIEW and not actionable,
        "current_approver_ids": list(approvers),
    }


def reviewer_route_counts(
    objects: Iterable[dict[str, Any]],
    *,
    review_path: str,
    reviewer_id: str,
    bindings: Iterable[dict[str, Any]] = (),
    fragments: Iterable[dict[str, Any]] | None = None,
) -> dict[str, int]:
    bindings = tuple(bindings)
    fragments = preserve_fragments(fragments) if fragments is not None else None
    routes = [
        route
        for obj in objects
        if (
            route := reviewer_route_for(
                obj,
                review_path=review_path,
                reviewer_id=reviewer_id,
                bindings=bindings,
                fragments=fragments,
            )
        ) is not None
    ]
    return _route_counts(routes)


def _route_counts(routes):
    return {
        "actionable_review_duties": sum(bool(row["actionable"]) for row in routes),
        "waiting_for_reviewer_duties": sum(
            bool(row["waiting_for_other_reviewer"]) for row in routes
        ),
        "actionable_structure_duties": sum(
            bool(row["actionable"]) and row["canonical_task"] == "structure"
            for row in routes
        ),
        "actionable_contextual_duties": sum(
            bool(row["actionable"]) and row["canonical_task"] == "contextual"
            for row in routes
        ),
        "actionable_batch_duties": sum(
            bool(row["actionable"]) and row["canonical_task"] == "batch"
            for row in routes
        ),
        "actionable_second_review_duties": sum(
            bool(row["actionable"]) and row["canonical_task"] == "second_review"
            for row in routes
        ),
    }


@diagnostic_phase('review_projection')
def review_work_projection(objects, *, review_path, reviewer_id, bindings=None, fragments=None):
    """One call-local duty calculation shared by a workboard's queues/counts.

    Reuse the existing single-object authority, including source and exact-tuple
    validation. Indexing bindings only narrows lookup; it never decides validity.
    Commands do not consume this disposable projection.
    """
    from collections import defaultdict
    by_object = defaultdict(list)
    for binding in bindings or ():
        by_object[str(binding.get('object_id') or '')].append(binding)
    duties, routes = {}, []
    for obj in objects:
        oid = str(obj.get('object_id') or '')
        current_bindings = by_object[oid]
        duty = review_duty_for(obj, review_path=review_path,
                               bindings=current_bindings, fragments=fragments)
        if duty is not None:
            duties[oid] = duty
            routes.append(_route_for_duty(obj, duty, reviewer_id=reviewer_id,
                                          bindings=current_bindings))
    return duties, _duty_counts(list(duties.values())), _route_counts(routes)


def review_repair_duties(
    objects: Iterable[dict[str, Any]],
    *,
    review_path: str,
) -> list[dict[str, Any]]:
    """Project open human content-repair work from current T9/T11 state."""
    from src.review.revision_workflow import knowledge_revision

    duties: list[dict[str, Any]] = []
    seen: set[str] = set()
    for obj in objects:
        if str(obj.get("object_type") or "") == "document":
            continue
        if not knowledge_revision(obj):
            continue
        governance = obj.get("governance")
        status = (
            str(governance.get("validation_status") or "")
            if isinstance(governance, dict)
            else ""
        )
        admission_blocked = admission_of(obj).get("gate_result") == GATE_BLOCKED
        if status != "revise" and not (
            status == "needs_review" and admission_blocked
        ):
            continue
        object_id = str(obj.get("object_id") or "")
        if not object_id or object_id in seen:
            continue
        seen.add(object_id)
        provenance = obj.get("provenance")
        duties.append(
            {
                "object_id": object_id,
                "object_version": str(obj.get("object_version") or ""),
                "canonical_object_hash": (
                    str(provenance.get("canonical_object_hash") or "")
                    if isinstance(provenance, dict)
                    else ""
                ),
                "stage": "repair",
                "lane": LANE_CONTEXTUAL,
                "review_path": review_path,
            }
        )
    return duties


def repair_duty_count(
    objects: Iterable[dict[str, Any]],
    *,
    review_path: str,
) -> int:
    return sum(
        str(obj.get("object_type") or "") != "document"
        and admission_of(obj).get("gate_result") == GATE_BLOCKED
        and (review_path != "boom" or bool((obj.get("metadata") or {}).get("decision_unit_construction")))
        for obj in objects
    )


SLOW_REVIEW_DUTY_TYPES = frozenset({"recommendation", "condition", "exception"})
SLOW_BOOM_DUTY_TYPES = frozenset({"node", "outcome"})


def is_slow_review_duty(obj: dict[str, Any], review_path: str | None = None, *, bindings=None, fragments=None) -> bool:
    """True for the researcher-required slow hand work (Protocol v2.19).

    Proposed or stored ``recommendation``, ``condition``, ``exception``, or
    any high-risk object. Headings stay in Koppen. Leftover unclassified is
    not this duty. MUST NOT auto-confirm types. MUST NOT treat leftover as
    light enough to skip four-eyes or to serve. On the boom path, ``node``
    and ``outcome`` are the duty types.
    """
    if obj.get("object_type") == "document":
        return False
    path = review_path or inferred_review_path(obj)
    if path != "boom" and not review_duty_for(
        obj, review_path=path, bindings=bindings, fragments=fragments
    ):
        return False
    return slow_review_kind(obj, review_path=path)


def slow_review_kind(obj: dict[str, Any], *, review_path: str) -> bool:
    """Classify work whose current duty was already established by its owner."""
    path = review_path
    if obj.get("object_type") == "document":
        return False
    if is_admission_blocked(obj, review_path=path):
        return False
    if review_lane(obj, review_path=path) == "fast":
        return False
    if content_requires_four_eyes(obj) or requires_four_eyes(obj):
        return True
    duty_types = SLOW_BOOM_DUTY_TYPES if path == "boom" else SLOW_REVIEW_DUTY_TYPES
    confirmed = obj.get("confirmed_object_type")
    stored = obj.get("object_type")
    proposed = obj.get("proposed_object_type")
    if confirmed in duty_types:
        return True
    if stored in duty_types:
        return True
    if proposed in duty_types:
        return True
    return False


def ordinary_review_queue(
    objects: Iterable[dict[str, Any]],
    review_path: str | None = None,
    *, bindings=None, fragments=None,
) -> list[dict[str, Any]]:
    rows = [
        obj
        for obj in objects
        if is_slow_review_duty(obj, review_path=review_path, bindings=bindings, fragments=fragments)
        and admission_of(obj).get("gate_result") != GATE_BLOCKED
    ]
    return rows if review_path == "boom" else sorted(rows, key=review_priority_rank)


def next_ordinary_object_id(
    objects: list[dict[str, Any]],
    current_id: str,
    *,
    review_path: str | None = None,
    bindings=None,
    fragments=None,
) -> str:
    queue = ordinary_review_queue(objects, review_path=review_path, bindings=bindings, fragments=fragments)
    ids = [str(obj.get("object_id") or "") for obj in queue if obj.get("object_id")]
    if current_id in ids:
        index = ids.index(current_id)
        if index + 1 < len(ids):
            return ids[index + 1]
    return ""
