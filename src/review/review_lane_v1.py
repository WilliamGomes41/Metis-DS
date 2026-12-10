"""Structural routing of the current review object."""

from typing import Any

from src.review.beslisboom_path_v1 import CLOSED_BOOM_TYPES


def _authoritative_review_type(obj: dict[str, Any]) -> str | None:
    confirmed = obj.get("confirmed_object_type")
    stored = obj.get("object_type")
    proposed = obj.get("proposed_object_type")
    if confirmed:
        return confirmed
    if stored and stored != "unclassified":
        return stored
    return proposed


def inferred_review_path(obj: dict[str, Any]) -> str:
    if (obj.get("metadata") or {}).get("decision_unit_construction"):
        return "boom"
    authoritative = _authoritative_review_type(obj)
    if authoritative in CLOSED_BOOM_TYPES or obj.get("proposed_object_type") in CLOSED_BOOM_TYPES:
        return "boom"
    return "richtlijn"


def review_lane(obj: dict[str, Any], review_path: str | None = None) -> str:
    """Queue routing from the first authoritative type. Not a speed switch.

    Confirmed type wins. Stored type wins over a stale proposal. Proposed
    type is used only when the object is still unclassified, so a human
    reclassification to recommendation cannot be batch-overwritten as heading.
    On the boom path, ``path`` is structure (fast) and never advice.
    """
    if obj.get("object_type") == "document":
        return "document"
    path = review_path or inferred_review_path(obj)
    authoritative = _authoritative_review_type(obj)
    if path == "boom":
        if authoritative == "path":
            return "fast"
        return "slow"
    if authoritative == "heading":
        return "fast"
    return "slow"
