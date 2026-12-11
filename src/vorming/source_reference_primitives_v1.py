"""Source identity and span shape shared by Vorming and Review."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from src.integrity_kernel import stable_hash
from src.verified_source_facts import VerifiedSourceFacts

LINKS_KEY = "confirmed_source_context"
ROLE_KEY = "source_role_review"
_UNKNOWN_SPAN = {"", "UNKNOWN"}


def role_of(obj: dict[str, Any]) -> dict[str, Any]:
    row = (obj.get("metadata") or {}).get(ROLE_KEY)
    return deepcopy(row) if isinstance(row, dict) else {}


def links_of(obj: dict[str, Any]) -> list[dict[str, Any]]:
    rows = (obj.get("metadata") or {}).get(LINKS_KEY)
    return deepcopy([row for row in rows if isinstance(row, dict)]) if isinstance(rows, list) else []


def literal_identity(obj: dict[str, Any]) -> str:
    """Read the identity of the literal source bound to this object."""
    if isinstance(obj, VerifiedSourceFacts):
        return obj.proof['literal_identity']
    return stable_hash({
        "content": obj.get("content") or {},
        "source": obj.get("source") or {},
        "fragments": (obj.get("provenance") or {}).get("source_fragments") or [],
        "semantic_spans": ((obj.get("metadata") or {}).get("semantic_passage") or {}).get("spans") or [],
    })


def _exact_bound(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def spans_are_exact(spans: Any) -> bool:
    """Validate span shape only; this is not proof of source resolution.

    A string, a bool, a negative start, an empty range, or an unknown
    source-span id is not exact. This reader does not reconstruct the span.
    """

    if not isinstance(spans, list) or not spans:
        return False
    for span in spans:
        if not isinstance(span, dict):
            return False
        if not str(span.get("block_id") or "").strip():
            return False
        start = span.get("start")
        end = span.get("end")
        if not _exact_bound(start) or not _exact_bound(end):
            return False
        if start < 0 or end <= start:
            return False
        if "source_span_id" in span and str(span.get("source_span_id") or "").strip() in _UNKNOWN_SPAN:
            return False
    return True


CONTRACT = "source-context-review-v1"
