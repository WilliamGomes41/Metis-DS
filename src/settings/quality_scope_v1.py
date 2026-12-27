"""Filters and current document access for Inzicht measurements."""
from datetime import date

from src.workflows.workflow_transaction_v1 import workflow_read_transaction


class QualityViewError(Exception):
    """A quality view that cannot be shown; ``status`` and a Dutch reason only."""

    def __init__(self, status: int, reason: str) -> None:
        super().__init__(reason)
        self.status = status
        self.reason = reason


def validate_filters(query) -> dict:
    filters = {k: query[k] for k in ("from", "to", "kind", "ingest", "route") if query.get(k)}
    try:
        for k in ("from", "to"):
            if k in filters:
                date.fromisoformat(filters[k])
        if filters.get("from", "") > filters.get("to", "9999-12-31"):
            raise ValueError("date_order")
    except ValueError as exc:
        raise QualityViewError(400, "Ongeldige periode") from exc
    return filters


# Current assignments are owned by workflow.documents + document_reviewers. Check the
# assigned rows against the transactionally maintained compact reviewer field in both layouts.
ASSIGNED_DOCUMENT = """(d.uploader_account_id = %(actor)s OR EXISTS (
    SELECT 1 FROM workflow.document_reviewers rr WHERE rr.snapshot_id=d.snapshot_id AND rr.account_id=%(actor)s))"""
DOCUMENT_INPUT_JOIN = """LEFT JOIN workflow.document_inputs di
    ON d.document_storage_version=1 AND di.snapshot_id=d.snapshot_id"""
REVIEWERS_CONSISTENT = """(d.document_storage_version<>1 OR di.snapshot_id IS NOT NULL) AND
    ARRAY(SELECT r.account_id FROM workflow.document_reviewers r WHERE r.snapshot_id=d.snapshot_id ORDER BY r.account_id)
    = ARRAY(SELECT a FROM jsonb_array_elements_text(CASE WHEN d.document_storage_version=1
          THEN COALESCE(di.metadata->'named_reviewers','[]') ELSE
          COALESCE(d.review_card_envelope->'named_reviewers',d.review_read_envelope->'named_reviewers',
                   d.envelope_payload->'named_reviewers','[]') END) a ORDER BY a)"""


def quality_documents(cards, account_id):
    return [row for row in cards if row.get("uploader_account_id") == account_id
            or account_id in (row.get("named_reviewers") or [])]


def current_quality_scope(state, account, snapshot_ids=None):
    """Only IDs and current assignment validity are needed for reauthorization."""
    if snapshot_ids is not None and not snapshot_ids:
        return set()
    where = ' AND d.snapshot_id=ANY(%(ids)s)' if snapshot_ids is not None else ''
    with workflow_read_transaction(state.workflow_document_store) as con:
        rows = con.execute(f"""SELECT d.snapshot_id, {REVIEWERS_CONSISTENT} AS valid
            FROM workflow.documents d {DOCUMENT_INPUT_JOIN}
            WHERE {ASSIGNED_DOCUMENT}{where}""", {'actor': account['account_id'], 'ids': list(snapshot_ids or ())}).fetchall()
    return {row['snapshot_id'] for row in rows if row['valid']}
