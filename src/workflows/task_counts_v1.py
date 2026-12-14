"""Role visibility for both workflow projections and the object-based queue."""
from src.ingest.document_registration_v1 import CAPTURED
from src.publication.publication_readiness_v1 import review_followup_queues
from src.review.beslisboom_path_v1 import review_path_for_klasse
from src.review.knowledge_path_v1 import is_structural_projection
from src.review.review_duty_v1 import reviewer_route_counts
from src.vorming.source_selection_v1 import PRE_REVIEW_BLOCKED


def visible_counts(roles, *, ingest, review, publish) -> dict[str, int]:
    return {
        "ingest": int(ingest or 0) if "researcher" in roles else 0,
        "tree": 0,  # Compatibility slot. Review owns assigned work.
        "review": review if "reviewer" in roles else 0,
        "publish": publish if "publisher" in roles else 0,
        "accounts": 0,
    }


def waiting_task_counts(self, account_id: str) -> dict[str, int]:
    account = self._account(account_id)
    roles = set(account["roles"])
    envelopes = self.list_envelopes()
    ingest = 0
    review = 0
    publish = 0
    for envelope in envelopes:
        objects = self._load_objects(envelope["snapshot_id"], remember=False)
        statuses = {(row.get("governance") or {}).get("validation_status") for row in objects}
        if envelope.get("uploader_account_id") == account_id and statuses & {"revise", "rejected"}:
            ingest += 1
        if (
            "publisher" in roles
            and envelope.get("state") == CAPTURED
            and envelope.get("publication_eligibility") != PRE_REVIEW_BLOCKED
            and not self.snapshot_is_published(envelope["snapshot_id"])
        ):
            publish += 1
    if "reviewer" in roles:
        for envelope in envelopes:
            sid = envelope["snapshot_id"]
            if account_id not in (envelope.get("named_reviewers") or []):
                continue
            if envelope.get("publication_eligibility") == PRE_REVIEW_BLOCKED:
                continue
            rows = self.snapshot_objects(sid)
            path = review_path_for_klasse(envelope["class"])
            bindings = self.object_review_bindings(sid)
            fragments = self.review_source_fragments(sid)
            routes = reviewer_route_counts(rows, review_path=path, reviewer_id=account_id,
                                           bindings=bindings, fragments=fragments)
            structure = path != "boom" and any(is_structural_projection(row)
                and (row.get("governance") or {}).get("validation_status") != "approved"
                for row in rows)
            followups = review_followup_queues(rows, review_path=path, bindings=bindings,
                                              fragments=fragments)
            if routes["actionable_review_duties"] or structure or any(followups.values()):
                review += 1
    return visible_counts(roles, ingest=ingest, review=review, publish=publish)
