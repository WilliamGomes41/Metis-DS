"""Single content-review predicate for knowledge candidates.

Derived from the row. This module does not write lifecycle, kind, or review
authority onto the object: those fields sit inside the canonical hash.

Content review requires a semantic selection, exact source spans, and an
allowed admission gate. Deterministic prose, headings, source records, and
coverage remainders are not knowledge candidates.
"""
from __future__ import annotations

from typing import Any

from src.review.review_object_kind_v1 import authoritative_review_type
from src.vorming.semantic_passage_v1 import SELECTION_ORIGIN_COVERAGE, SELECTION_ORIGIN_PROPOSAL
from src.vorming.source_reference_primitives_v1 import spans_are_exact

GATE_ALLOWED = "allowed"
GATE_BLOCKED = "blocked"


def _metadata(obj: dict[str, Any]) -> dict[str, Any]:
    metadata = obj.get("metadata")
    return metadata if isinstance(metadata, dict) else {}


def _semantic(obj: dict[str, Any]) -> dict[str, Any] | None:
    semantic = _metadata(obj).get("semantic_passage")
    return semantic if isinstance(semantic, dict) else None


def _origin(obj: dict[str, Any]) -> str:
    semantic = _semantic(obj)
    if semantic is None:
        return ""
    return str(semantic.get("selection_origin") or "").strip()


def _gate(obj: dict[str, Any]) -> str:
    admission = _metadata(obj).get("admission")
    if not isinstance(admission, dict):
        return ""
    # Admission is a closed decision. Never repair malformed persisted evidence.
    result = admission.get("gate_result")
    return result if isinstance(result, str) else ""


def _spans(obj: dict[str, Any]) -> list[Any] | None:
    semantic = _semantic(obj)
    if semantic is None or "spans" not in semantic:
        return None
    spans = semantic.get("spans")
    return spans if isinstance(spans, list) else []


def is_structural_projection(obj: dict[str, Any]) -> bool:
    """Structure only while the stored row is still a heading or unclassified.

    A stored or confirmed knowledge type wins. Otherwise a stale proposed
    heading would keep a reclassified recommendation out of content review.
    """

    stored = str(obj.get("object_type") or "").strip()
    proposed = str(obj.get("proposed_object_type") or "").strip()
    confirmed = str(obj.get("confirmed_object_type") or "").strip()
    if confirmed not in {"", "heading"} or stored not in {"", "heading", "unclassified"}:
        return False
    if stored == "heading" or confirmed == "heading" or proposed == "heading":
        return True
    semantic = _semantic(obj)
    if semantic is None:
        return False
    if semantic.get("structural") is True:
        return True
    return _origin(obj) == "not_applicable"


def has_exact_source_spans(obj: dict[str, Any]) -> bool:
    spans = _spans(obj)
    if spans is None:
        return False
    return spans_are_exact(spans)


def _lineage_claimed(obj: dict[str, Any]) -> bool:
    return _spans(obj) is not None


def content_reviewable(obj: dict[str, Any]) -> bool:
    """Content review is only an admitted semantic candidate with exact spans.

    A deterministic row, a heading, a source record, or a coverage remainder
    is not a knowledge candidate. Boom construction does not use this predicate.
    """

    from src.review.beslisboom_path_v1 import is_boom_object
    if is_boom_object(obj):
        return False
    if str(obj.get("object_type") or "").strip() == "document":
        return False
    if is_structural_projection(obj):
        return False
    from src.vorming.source_accountability_v1 import is_source_record
    if is_source_record(obj):
        return False
    from src.vorming.semantic_passage_v1 import CANDIDATE_SELECTION_ORIGINS
    if _origin(obj) not in CANDIDATE_SELECTION_ORIGINS:
        return False
    return _gate(obj) == GATE_ALLOWED and has_exact_source_spans(obj)


def candidate_lifecycle(obj: dict[str, Any]) -> str:
    """Derived lifecycle. Never written back onto the canonical object."""

    if is_structural_projection(obj):
        return "structure"
    from src.vorming.source_accountability_v1 import is_source_record
    if is_source_record(obj) or _origin(obj) == SELECTION_ORIGIN_COVERAGE:
        return "source"
    from src.vorming.semantic_passage_v1 import CANDIDATE_SELECTION_ORIGINS
    if _origin(obj) in CANDIDATE_SELECTION_ORIGINS and not has_exact_source_spans(obj):
        return "materialisation_failed"
    if _gate(obj) == GATE_BLOCKED:
        return "blocked"
    if content_reviewable(obj):
        return "admitted"
    return str((obj.get("governance") or {}).get("validation_status") or "")


def knowledge_publication_blockers(obj: dict[str, Any], *, fragments=None) -> list[str]:
    """Blockers that stop a binding from authorizing knowledge publication.

    Publication uses the same candidate boundary as content review. A stored
    approval stays historical evidence and is not rewritten.
    """

    blockers: list[str] = []
    if is_structural_projection(obj):
        blockers.append("structural_projection_not_knowledge")
    if _lineage_claimed(obj) and not source_lineage_resolves(obj, fragments=fragments):
        blockers.append("source_lineage_incomplete")
    if _gate(obj) == GATE_BLOCKED:
        blockers.append("admission_blocked")
    if not content_reviewable(obj) and not blockers:
        blockers.append("not_knowledge_candidate")
    return blockers

def source_lineage_resolves(obj: dict[str, Any], *, fragments) -> bool:
    """Fail closed on persisted lineage without authoritative source input.

    Row-only predicates derive routing. New review/publication authority must
    additionally resolve against the verified snapshot's retained extraction.
    This reader never stamps or rewrites a persisted object or binding.
    """
    from src.review.review_card_proof_v1 import ReviewFactSources
    if isinstance(fragments, ReviewFactSources):
        return fragments.proof_for(obj)['lineage']
    if fragments is None or not has_exact_source_spans(obj):
        return False
    from src.vorming.knowledge_materialisation_v1 import validate_materialised_candidate
    try:
        validate_materialised_candidate(obj, fragments=fragments)
    except (ValueError, KeyError, TypeError):
        return False
    return True


def is_knowledge_object(obj: dict[str, Any], review_path: str | None = None) -> bool:
    """Documents, headings, boom paths and source records are not knowledge objects."""
    if str(obj.get("object_type") or "") == "document":
        return False
    # On the boom path a ``path`` is structure, never advice (review_lane).
    if review_path == "boom" and authoritative_review_type(obj) == "path":
        return False
    return candidate_lifecycle(obj) not in {"structure", "source"}
