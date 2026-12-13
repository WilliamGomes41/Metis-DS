"""Repair a broken sentence using only the adjacent, verified source passage."""
from __future__ import annotations

import re
from copy import deepcopy
from typing import Any

from src.console_error import ConsoleError
from src.review.open_original_v1 import researcher_visible_prose
from src.vorming.admission_gate_v1 import admission_of
from src.vorming.knowledge_materialisation_v1 import MaterialisationError, materialise_knowledge_candidates


def accept_source_continuation(
    self,
    *,
    actor_id: str,
    snapshot_id: str,
    object_id: str,
    expected_revision: str | None = None,
) -> dict[str, Any]:
    """Create a reviewable revision from one literal adjacent continuation."""
    reviewer = self._require_role(actor_id, "reviewer")
    envelope = self._envelope(snapshot_id)
    if actor_id not in envelope["named_reviewers"]:
        raise ConsoleError("reviewer_not_named_on_snapshot")
    current = self.snapshot_objects(snapshot_id, for_update=True)
    index = next((i for i, row in enumerate(current) if row.get("object_id") == object_id), -1)
    if index < 0:
        raise ConsoleError("unknown_object")
    target = current[index]
    if (target.get('metadata') or {}).get('human_annotation'):
        raise ConsoleError('annotation_source_owned')
    proposal = admission_of(target).get("expand_merge") or {}
    parts = list(proposal.get("parts") or [])
    if (
        proposal.get("kind") != "sentence_continuation"
        or not proposal.get("source_bound")
        or len(parts) != 2
    ):
        raise ConsoleError("source_continuation_not_available")
    neighbor = None
    for row in current[index + 1 :]:
        if row.get("object_type") == "document" or row.get("object_type") == "heading" or row.get("proposed_object_type") == "heading":
            continue
        neighbor = row
        break
    neighbor_text = re.sub(r"\s+", " ", str((neighbor or {}).get("content", {}).get("clean_text") or "")).strip()
    if neighbor is None or not neighbor_text.startswith(parts[1]):
        raise ConsoleError("source_continuation_changed")
    merged_text = re.sub(r"\s+", " ", str(proposal.get("merged_text") or "")).strip()
    target_text = re.sub(r"\s+", " ", str((target.get("content") or {}).get("clean_text") or "")).strip()
    if parts[0] != target_text or merged_text != f"{parts[0]} {parts[1]}":
        raise ConsoleError("source_continuation_changed")
    target_source = researcher_visible_prose(
        str(self.open_source_passage(snapshot_id=snapshot_id, object_id=object_id).get("passage") or "")
    )
    neighbor_source = researcher_visible_prose(
        str(self.open_source_passage(snapshot_id=snapshot_id, object_id=str(neighbor["object_id"])).get("passage") or "")
    )
    if parts[0] not in target_source or parts[1] not in neighbor_source:
        raise ConsoleError("source_continuation_not_literal")

    source_path, _ = self._verified_source_bytes(envelope)
    fragments = self._read_source_fragments(envelope, source_path)
    selection = _validate_selection(
        target, neighbor, merged_text, unused_characters=len(neighbor_text) - len(parts[1]),
        document_id=envelope["document_id"], fragments=fragments,
    )
    return self.correct_object(
        actor_id=reviewer["account_id"],
        snapshot_id=snapshot_id,
        object_id=object_id,
        patch={
            "reason": "Afgebroken zin aangevuld met direct aansluitende brontekst.",
            "operations": [
                {"op": "set", "path": "content.clean_text", "value": merged_text},
                {"op": "set", "path": "content.raw_text", "value": merged_text},
            ],
        },
        additional_source_fragments=list((neighbor.get("provenance") or {}).get("source_fragments") or []),
        materialisation_decision=selection,
        rereview_scope="object",
        expected_revision=expected_revision,
    )


def _validate_selection(target, neighbor, merged_text, *, unused_characters, document_id, fragments):
    """Validate the exact spans against the frozen source before any correction."""
    spans = deepcopy((target.get("metadata") or {}).get("semantic_passage", {}).get("spans") or [])
    following = deepcopy((neighbor.get("metadata") or {}).get("semantic_passage", {}).get("spans") or [])
    if not spans or len(following) != 1:
        raise ConsoleError("materialisation_span_invalid")
    following[0]["end"] -= unused_characters
    if (spans[-1]["block_id"] == following[0]["block_id"]
            and following[0]["start"] == spans[-1]["end"] + 1):
        spans[-1]["end"] = following[0]["end"]
    else:
        spans.extend(following)
    selection = {"decision_kind": "semantic_selection", "selection_origin": "proposal_selected",
                 "spans": spans, "source_text": merged_text}
    try:
        materialise_knowledge_candidates([selection], document_id=document_id, fragments=fragments)
    except MaterialisationError as exc:
        raise ConsoleError("pre_review_llm_proposal_rejected", exc.code) from exc
    return selection
