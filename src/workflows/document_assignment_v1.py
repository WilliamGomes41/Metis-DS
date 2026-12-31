"""Shared document and reviewer projections for queries over workflow.documents d."""

REVIEWERS_CONSISTENT = """(SELECT COALESCE(jsonb_agg(v ORDER BY v),'[]'::jsonb)
    FROM jsonb_array_elements(COALESCE({envelope}->'named_reviewers','[]'::jsonb)) v)
    = (SELECT COALESCE(jsonb_agg(r.account_id ORDER BY r.account_id),'[]'::jsonb)
       FROM workflow.document_reviewers r WHERE r.snapshot_id=d.snapshot_id)"""

# Keep the stable function behind a per-row projection. OFFSET 0 prevents
# PostgreSQL from inlining it into each field and each metadata-key lookup.
CURRENT_DOCUMENT = """CROSS JOIN LATERAL (
    SELECT workflow.current_document_envelope(d::workflow.documents) AS payload OFFSET 0
) doc"""

# Authorize against the current document, never a cached review card.
ASSIGNED_DOCUMENT = """(d.uploader_account_id = %(actor)s OR EXISTS (
    SELECT 1 FROM workflow.document_reviewers rr WHERE rr.snapshot_id=d.snapshot_id AND rr.account_id=%(actor)s))"""
VALID_ASSIGNMENT = REVIEWERS_CONSISTENT.format(envelope="doc.payload")
