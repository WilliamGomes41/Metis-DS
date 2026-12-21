"""Risk projection, review duties and verification of historical releases.

# release-control-evidence: scope/belofte
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from copy import deepcopy

from src.review.four_eyes_rules_v1 import (
    historical_requires_four_eyes,
    mark_four_eyes_on_object,
    requires_four_eyes,
)
from src.review.review_policy_rules_v1 import CONTRACT, MANAGED_CONTRACT


def test_mark_four_eyes_preserves_managed_policy_and_completion():
    policy = {
        "contract": MANAGED_CONTRACT, "revision": 2, "primary": "first",
        "assignments": [{"reviewer_id": "second", "participation": "required", "status": "active"}],
        "minimum_required": 2, "review_basis": None,
    }
    governance = {
        "review_policy": policy,
        "second_review": {"required": True, "status": "approved", "reviewer": "second"},
    }
    obj = {"governance": deepcopy(governance), "risk": {"requires_second_review": False}}

    mark_four_eyes_on_object(obj, confirmed_type="exception")

    assert obj["governance"] == governance
    assert obj["risk"] == {"risk_fields": ["exception"], "requires_second_review": False}
    assert requires_four_eyes(obj)
    assert historical_requires_four_eyes(obj)


def test_mark_four_eyes_keeps_historical_risk_separate_from_required_review():
    obj = {"risk": {"risk_level": "high"}}
    mark_four_eyes_on_object(obj)
    assert obj["governance"]["second_review"]["status"] == "pending"
    assert historical_requires_four_eyes(obj)
    assert not requires_four_eyes(obj)

    obj["metadata"] = {"review_policy": {
        "contract": CONTRACT, "revision": 1, "primary": "first", "assignments": [],
    }}
    mark_four_eyes_on_object(obj)
    assert obj["risk"]["requires_second_review"] is True
    assert not historical_requires_four_eyes(obj)
    assert not requires_four_eyes(obj)


def test_mark_four_eyes_distinguishes_optional_and_required_reviewers():
    assignment = {"reviewer_id": "second", "participation": "optional"}
    obj = {"metadata": {"review_policy": {
        "contract": CONTRACT, "revision": 1, "primary": "first", "assignments": [assignment],
    }}, "risk": {"requires_second_review": True}}
    mark_four_eyes_on_object(obj)
    assert obj["risk"]["requires_second_review"] is False
    assert not requires_four_eyes(obj)

    assignment["participation"] = "required"
    mark_four_eyes_on_object(obj)
    assert obj["risk"]["requires_second_review"] is True
    assert obj["governance"]["second_review"]["required"] is True
    assert requires_four_eyes(obj)
