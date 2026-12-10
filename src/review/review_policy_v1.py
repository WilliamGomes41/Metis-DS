"""Explicit WorkingRevision participation, with unchanged absent-policy legacy rules.

The envelope owns the policy. Objects carry its exact projection in immutable
v1 metadata or mutable v2 governance so shared gates need no ambient console.
Publication verifies those projections against the envelope authority.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any
from src.review.review_policy_rules_v1 import (
    CONTRACT, MANAGED_CONTRACT, archived_required, object_policy,
    participants, required_reviewers, validate_managed_policy, validate_policy,
)

def missing_reviewers(obj: dict[str, Any], bindings: list[dict[str, Any]]) -> set[str]:
    from src.review.review_duty_v1 import exact_current_approver_ids

    policy = object_policy(obj)
    return (required_reviewers(policy) - set(exact_current_approver_ids(obj, bindings))) | archived_required(policy) if policy else set()


def project_policy(objects: list[dict[str, Any]], policy: dict[str, Any]) -> None:
    from src.review.four_eyes_rules_v1 import mark_four_eyes_on_object
    from src.integrity_kernel import stamp_canonical_hashes

    for obj in objects:
        if policy.get("contract") == MANAGED_CONTRACT:
            obj.setdefault("governance", {})["review_policy"] = deepcopy(policy)
        else:
            obj.setdefault("metadata", {})["review_policy"] = deepcopy(policy)
        mark_four_eyes_on_object(obj)
        stamp_canonical_hashes(obj)
