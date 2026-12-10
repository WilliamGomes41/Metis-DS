"""Read the authoritative object type for Review routing."""
from __future__ import annotations

from typing import Any


def authoritative_review_type(obj: dict[str, Any]) -> str:
    confirmed = str(obj.get("confirmed_object_type") or "").strip()
    if confirmed:
        return confirmed
    stored = str(obj.get("object_type") or "").strip()
    if stored and stored != "unclassified":
        return stored
    return str(obj.get("proposed_object_type") or "").strip()
