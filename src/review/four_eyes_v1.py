"""Four-eyes obligations and content advice on the exact current review tuple."""
from __future__ import annotations

from typing import Any, Iterable

from src.g2_source_store import is_g2_locator
from src.review.review_risk_fields_v1 import HIGH_RISK_FIELDS
from src.review.reviewer_identity_v1 import (
    FORBIDDEN_REVIEWER_IDENTITIES,
    is_forbidden_reviewer,
    reviewer_is_agent,
)
from src.review.four_eyes_rules_v1 import (
    content_requires_four_eyes, historical_requires_four_eyes, mark_four_eyes_on_object, present_risk_fields,
    requires_four_eyes,
)


def eligible_tuple_reviewers(
    bindings: Iterable[dict[str, Any]],
    *,
    object_id: str,
    uploader_id: str | None = None,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in bindings:
        if not row.get("valid"):
            continue
        if row.get("decision") != "approve":
            continue
        if row.get("object_id") != object_id:
            continue
        if reviewer_is_agent(row):
            continue
        reviewer_id = str(row.get("reviewer_id") or row.get("reviewer") or "")
        if not reviewer_id or reviewer_id in seen:
            continue
        seen.add(reviewer_id)
        out.append(row)
    return out


def four_eyes_satisfied(
    bindings: Iterable[dict[str, Any]],
    *,
    object_id: str,
    uploader_id: str,
) -> bool:
    eligible = eligible_tuple_reviewers(bindings, object_id=object_id, uploader_id=uploader_id)
    if len(eligible) < 2:
        return False
    others = [row for row in eligible if str(row.get("reviewer_id")) != str(uploader_id)]
    if not others:
        return False
    return True


# D-SEC-3: de enige contractblocker die de console zelf afhandelt (met de echte
# G2-readback). Elke andere contractblocker MOET publicatie weigeren. Deze set
# MAG NIET breder worden zonder contractwijziging en test.
CONSOLE_VERIFIED_BLOCKERS = frozenset({"blocked_pending_immutable_locator"})


def second_approval_required(envelope: dict[str, Any]) -> bool:
    """#1067: the chosen review configuration cannot be met by one approval.

    The publication gate owns this question, so the route asks it here and never says publication is next
    while the gate still waits for a second named reviewer (v1 ``two_others`` included). It asks
    ``configured_approval`` itself, the rule ``publish_authorization_contract`` applies.
    """
    from src.review.review_configuration_v1 import configured_approval, effective_configuration
    effective = effective_configuration(envelope)
    if effective["needs_choice"] or effective.get("source") != "chosen":
        return False
    uploader = str(envelope.get("uploader_account_id") or "")
    for person in {uploader, *effective["reviewers"]} - {""}:
        met, four_ok = configured_approval(effective, {person}, uploader_id=uploader)
        if met and (four_ok or not effective["four_eyes_required"]):
            return False
    return True


def document_requires_second_review(envelope: dict[str, Any], entries: Iterable[dict[str, Any]]) -> bool:
    """Read the document obligation before object materialisation."""
    from src.review.review_policy_rules_v1 import required_reviewers
    policy = envelope.get("review_policy")
    return len(required_reviewers(policy)) > 1 if policy else second_approval_required(envelope)


def advice_applies(obj: dict[str, Any]) -> bool:
    """A risky knowledge passage that still has a review or publication path.

    Documents, structural rows and rejected, superseded or returned passages get no advice.
    """
    from src.review.knowledge_path_v1 import is_structural_projection
    from src.review.review_duty_v1 import _terminal_without_open_review
    return (obj.get("object_type") != "document" and not is_structural_projection(obj)
            and not _terminal_without_open_review(obj) and content_requires_four_eyes(obj))


def four_eyes_advice_unfollowed(obj: dict[str, Any], bindings: Iterable[dict[str, Any]], *, uploader_id: str,
                                review_configuration: dict[str, Any] | None = None) -> bool:
    """Risky content whose exact current authorized approvals do not form two independent eyes.

    The advice reads the approvals themselves, so another publication blocker never
    changes it, and it covers a passage that has no approval yet.
    """
    if not content_requires_four_eyes(obj):
        return False
    from src.review.review_duty_v1 import exact_current_approver_ids
    from src.review.review_policy_rules_v1 import object_policy, participants
    bindings = list(bindings)
    object_id = obj.get("object_id") or ""
    current_ids = set(exact_current_approver_ids(obj, bindings))
    approved = [row for row in eligible_tuple_reviewers(bindings, object_id=object_id, uploader_id=uploader_id)
                if str(row.get("reviewer_id") or "") in current_ids]
    try:
        policy = object_policy(obj)
    except ValueError:
        # Invalid policy state keeps its own readiness blocker; the advice is not shown as followed.
        return True
    if policy is None and review_configuration is not None and review_configuration.get("source") == "chosen":
        from src.review.review_configuration_v1 import configured_approval, validate_configuration
        try:
            configured = validate_configuration(review_configuration, uploader_id=uploader_id)
        except ValueError:
            return True
        return not configured_approval(configured, {str(row.get("reviewer_id") or "") for row in approved},
                                       uploader_id=uploader_id)[1]
    allowed = set(participants(policy)) if policy is not None else None
    return not four_eyes_satisfied((row for row in approved if allowed is None or row.get("reviewer_id") in allowed),
                                   object_id=object_id, uploader_id=uploader_id)


def publish_authorization_contract(
    *,
    obj: dict[str, Any],
    bindings: Iterable[dict[str, Any]],
    uploader_id: str,
    immutable_locator: str | None,
    envelope_review_passes: dict[str, Any] | None = None,
    review_path: str = "richtlijn",
    fragments: Iterable[dict[str, Any]] | None = None,
    review_configuration: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Contract any future publish path MUST check. Does not convert G2 to PASS."""
    bindings = list(bindings)
    blockers: list[str] = []
    if not isinstance(uploader_id, str) or not uploader_id.strip():
        # Sherlock-voorwaarde 3: zonder uploader-identiteit MOET de poort dicht.
        blockers.append("uploader_identity_missing")
        uploader_id = ""
    object_id = obj.get("object_id") or ""
    eligible = eligible_tuple_reviewers(bindings, object_id=object_id, uploader_id=uploader_id)
    from src.review.knowledge_path_v1 import knowledge_publication_blockers
    from src.vorming.admission_gate_v1 import is_boom_object
    if review_path == "boom":
        knowledge_blockers = [] if is_boom_object(obj) else ["invalid_boom_object"]
    elif review_path == "richtlijn":
        knowledge_blockers = knowledge_publication_blockers(obj, fragments=fragments)
    else:
        knowledge_blockers = ["invalid_review_path"]
    if knowledge_blockers:
        eligible = []
        blockers.extend(knowledge_blockers)
    else:
        from src.review.review_duty_v1 import exact_current_approver_ids
        current_ids = set(exact_current_approver_ids(obj, bindings))
        eligible = [
            row
            for row in eligible
            if str(row.get("reviewer_id") or "") in current_ids
        ]
    independence = any(str(row.get("reviewer_id")) != str(uploader_id) for row in eligible)
    from src.review.review_policy_rules_v1 import object_policy, participants
    from src.review.review_policy_v1 import missing_reviewers
    policy = object_policy(obj)
    if policy is not None:
        missing = missing_reviewers(obj, eligible)
        independence = not missing
        if missing:
            blockers.append("required_policy_review_missing")
    configured = None
    if policy is None and review_configuration is not None and review_configuration.get("source") == "chosen":
        from src.review.review_configuration_v1 import configured_approval, validate_configuration
        try:
            configured = validate_configuration(review_configuration, uploader_id=uploader_id)
        except ValueError:
            blockers.append("review_configuration_invalid")
            independence = False
        else:
            approver_ids = {str(row.get("reviewer_id") or "") for row in eligible}
            independence, configured_pair = configured_approval(configured, approver_ids, uploader_id=uploader_id)
            if not independence:
                blockers.append("review_configuration_approval_missing")
    if not eligible:
        blockers.append("object_tuple_required")
    if policy is None and configured is None and not independence:
        blockers.append("second_named_reviewer_required")
    four_eyes_needed = requires_four_eyes(obj, review_configuration=configured)
    if configured is not None:
        independent_pair = configured_pair
    else:
        allowed = set(participants(policy)) if policy is not None else None
        independent_pair = four_eyes_satisfied(
            (row for row in eligible if allowed is None or row.get("reviewer_id") in allowed),
            object_id=object_id, uploader_id=uploader_id)
    four_ok = independent_pair and (policy is None or not missing)
    if four_eyes_needed and not four_ok:
        blockers.append("four_eyes_required")
    # Envelope ticks never authorize publish, even when present.
    _ = envelope_review_passes
    if not is_g2_locator(immutable_locator):
        blockers.append("blocked_pending_immutable_locator")
    unique_blockers = list(dict.fromkeys(blockers))
    authorization_blockers = [code for code in unique_blockers if code not in CONSOLE_VERIFIED_BLOCKERS]
    return {
        "authorization_blockers": authorization_blockers,
        "authorization_ok": not authorization_blockers,
        "object_id": object_id,
        "tuple_authorization": bool(eligible),
        "independence_satisfied": independence,
        "four_eyes_required": four_eyes_needed,
        "four_eyes_advice_unfollowed": four_eyes_advice_unfollowed(
            obj, bindings, uploader_id=uploader_id, review_configuration=review_configuration),
        "four_eyes_satisfied": four_ok if four_eyes_needed else True,
        "envelope_review_passes_authorizes": False,
        "publish_allowed": False,
        "g2": "BLOCKED",
        "blockers": unique_blockers,
    }
