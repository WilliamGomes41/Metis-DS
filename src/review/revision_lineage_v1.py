"""Identify revisions in scope for the exact knowledge lineage contract."""
from __future__ import annotations




LINEAGE_KEY = "revision_lineage"


def lineage_evidence(obj):
    return (obj.get("metadata") or {}).get(LINEAGE_KEY)


def knowledge_revision(obj):
    """Scope includes blocked selected candidates; excludes source/structure/boom."""
    if ((obj.get("metadata") or {}).get("semantic_passage") or {}).get("formation_mode") == "decision-tree-annotation-v1":
        return True
    if lineage_evidence(obj) is not None:
        return True
    from src.review.beslisboom_path_v1 import is_boom_object
    from src.review.knowledge_path_v1 import is_structural_projection
    from src.vorming.source_accountability_v1 import is_source_record
    if (obj.get("object_type") == "document" or is_boom_object(obj)
            or is_structural_projection(obj) or is_source_record(obj)):
        return False
    semantic = (obj.get("metadata") or {}).get("semantic_passage") or {}
    return semantic.get("selection_origin") in {"proposal_selected", "human_annotation"}
