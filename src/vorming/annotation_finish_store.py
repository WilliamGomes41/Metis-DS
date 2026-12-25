"""Revision-specific attribution for the authorized confirmation page."""


def provenance(console, document):
    # Only use the exact revisions from the authorized overview, even during concurrent edits.
    with console.workflow_document_store._connect() as con:
        rows = con.execute("""
            SELECT v.annotation_id, v.revision, a.display_name, v.recorded_at AT TIME ZONE 'Europe/Amsterdam' AS stamp
            FROM workflow.annotation_heads h
            JOIN workflow.annotation_versions v USING (snapshot_id, annotation_id, revision)
            JOIN workflow.accounts a ON a.account_id = v.author_id
            WHERE h.snapshot_id = %s
        """, (document,))
        return {(r['annotation_id'], r['revision']): (r['display_name'], r['stamp']) for r in rows}
