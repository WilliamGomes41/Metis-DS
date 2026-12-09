"""Read the source pinned to an annotation set."""
from src.vorming.human_annotation_contract_v1 import fail
from src.vorming.source_extraction_record_v1 import stored_extraction


def owns_source(console, snapshot_id):
    if not snapshot_id:
        return False
    with console.workflow_document_store._connect() as con:
        return con.execute('SELECT 1 FROM workflow.annotation_sets WHERE snapshot_id=%s', (snapshot_id,)).fetchone() is not None


def read_set(console, snapshot_id):
    with console.workflow_document_store._connect() as con:
        row = con.execute('SELECT s.*,e.payload AS extraction FROM workflow.annotation_sets s '
            'JOIN workflow.prepared_extraction_versions e ON e.record_hash=s.extraction_hash WHERE s.snapshot_id=%s', (snapshot_id,)).fetchone()
    if row is None:
        fail('annotation_source_not_prepared')
    fragments = stored_extraction({**row['source_identity'], 'prepared_source_extraction': row['extraction']})
    if row['extraction']['record_hash'] != row['extraction_hash'] or fragments is None:
        fail('annotation_representation_stale')
    return row, fragments
