"""Audit evidence for a first review decision."""
from __future__ import annotations

from copy import deepcopy

from src.integrity_kernel import compute_canonical_object_hash
from src.review.review_ledger import append_event
from src.settings.quality_evidence_v1 import review_evidence


def prepare_review_event(ledger_path, *, envelope, quality_before, updated_target, track, decision,
                         snapshot_id, object_id, reviewer, actor_id, review_domain, transition_evidence,
                         comment, proposed_correction, interaction_evidence, recommendation_review):
    """Capture evidence now and append it only inside the existing store commit."""
    ledger_details = {
        "review_snapshot_hash": compute_canonical_object_hash(updated_target),
        **transition_evidence,
        "comment": str(comment or ""),
        "proposed_correction": str(proposed_correction or ""),
        "snapshot_id": snapshot_id,
        "review_interaction": deepcopy(interaction_evidence),
        **({"recommendation_review": recommendation_review} if recommendation_review is not None else {}),
        "reviewer_id": actor_id,
        "confirmed_object_type": updated_target.get("confirmed_object_type"),
        "review_domain": review_domain,
        "quality_evidence": review_evidence(envelope, quality_before, updated_target),
    }

    def record():
        append_event(
            ledger_path,
            event_type=(f"{track}_review_{decision}" if review_domain == "content"
                        else f"{review_domain}_{decision}"),
            object_id=object_id,
            object_version=str(updated_target.get("object_version") or ""),
            actor=reviewer["username"],
            details=ledger_details,
        )

    return record
