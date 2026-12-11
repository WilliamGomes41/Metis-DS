"""Read exact review obligations and project content-bound risk facts."""
from __future__ import annotations

from typing import Any
from src.review.review_risk_fields_v1 import HIGH_RISK_FIELDS


def present_risk_fields(obj: dict[str, Any]) -> list[str]:
    risk = obj.get("risk") or {}
    found: list[str] = []
    for field in risk.get("risk_fields") or []:
        if field in HIGH_RISK_FIELDS and field not in found:
            found.append(field)
    logic = obj.get("logic") or {}
    if logic.get("score_points") is not None and "score_points" not in found:
        found.append("score_points")
    threshold = logic.get("result_threshold") or {}
    if threshold.get("threshold") is not None and "score_threshold" not in found:
        found.append("score_threshold")
    if threshold.get("operator") and "operator" not in found:
        found.append("operator")
    if threshold.get("unit") and "unit" not in found:
        found.append("unit")
    for predicate in logic.get("predicates") or []:
        if predicate.get("operator") and "operator" not in found:
            found.append("operator")
        if predicate.get("unit") and "unit" not in found:
            found.append("unit")
        field = str(predicate.get("field") or "")
        if "age" in field and "age_boundary" not in found:
            found.append("age_boundary")
        if "dose" in field or "dosering" in field:
            if "dosage" not in found:
                found.append("dosage")
    md = obj.get("metadata") or {}
    for field in HIGH_RISK_FIELDS:
        value = md.get(field)
        if value not in (None, "", False) and value != [] and field not in found:
            found.append(field)
    return found


def requires_four_eyes(obj: dict[str, Any], *, review_configuration: dict[str, Any] | None = None,
                       confirmed_type: str | None = None) -> bool:
    """Read the effective policy, falling back to the chosen configuration."""
    from src.review.review_policy_rules_v1 import object_policy, required_reviewers
    policy = object_policy(obj)
    if policy is not None:
        return len(required_reviewers(policy)) > 1
    return bool(review_configuration and review_configuration.get("source") == "chosen"
                and review_configuration.get("four_eyes_required"))


def historical_requires_four_eyes(obj: dict[str, Any], *, confirmed_type: str | None = None) -> bool:
    """The rule before 2026-10-23, where a policy replaced the content check.

    Only for re-verifying releases that were published under that rule.
    """
    from src.review.review_policy_rules_v1 import object_policy, required_reviewers
    policy = object_policy(obj)
    if policy is not None:
        return len(required_reviewers(policy)) > 1
    return content_requires_four_eyes(obj, confirmed_type=confirmed_type)


def content_requires_four_eyes(obj: dict[str, Any], *, confirmed_type: str | None = None) -> bool:
    confirmed = confirmed_type or obj.get("confirmed_object_type")
    if confirmed == "exception":
        return True
    risk = obj.get("risk") or obj.get("metadata") or {}
    if (risk.get("risk_level") or (obj.get("metadata") or {}).get("risk_level")) == "high":
        return True
    return bool(present_risk_fields(obj))


def mark_four_eyes_on_object(obj: dict[str, Any], *, confirmed_type: str | None = None) -> None:
    from src.review.review_policy_rules_v1 import object_policy, MANAGED_CONTRACT
    policy = object_policy(obj)
    confirmed = confirmed_type or obj.get("confirmed_object_type")
    needed = content_requires_four_eyes(obj, confirmed_type=confirmed) or requires_four_eyes(obj)
    risk = obj.setdefault("risk", {})
    fields = present_risk_fields(obj)
    if confirmed == "exception" and "exception" not in fields:
        fields.append("exception")
    risk["risk_fields"] = fields
    if policy and policy["contract"] == MANAGED_CONTRACT:
        # Risk facts still follow content/type changes. Membership itself does
        # not rewrite hash-bound risk flags; gates read effective governance.
        return
    if needed:
        if confirmed == "exception" or risk.get("risk_level") == "high":
            risk["risk_level"] = "high"
        else:
            risk.setdefault("risk_level", "standard")
        risk["requires_second_review"] = True
        # Schema compatibility until KO-6: content-bound risk requires the
        # matching shape. Existing completion metadata is never synchronized.
        governance = obj.setdefault("governance", {})
        second = governance.get("second_review")
        if not isinstance(second, dict) or not second.get("required"):
            governance["second_review"] = {
                "required": True, "status": "pending", "reviewer": None,
                "review_date": None, "snapshot_hash": None,
            }
    else:
        risk.setdefault("risk_level", "standard")
        from src.review.review_policy_rules_v1 import object_policy
        if object_policy(obj) is not None:
            risk["requires_second_review"] = False
        else:
            risk.setdefault("requires_second_review", False)
